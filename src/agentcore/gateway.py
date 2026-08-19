from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from agentcore.agents import AgentProfile, list_agents
from agentcore.application import load_application
from agentcore.router import ModelRoute


def _state_dir(root: Path) -> Path:
    return root / ".agentcore"


def ensure_gateway_key(root: str | Path) -> str:
    root = Path(root).expanduser().resolve()
    env_value = os.getenv("AGENTCORE_GATEWAY_KEY", "").strip()
    if env_value:
        return env_value
    path = _state_dir(root) / "gateway.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = "sk-agentcore-" + secrets.token_urlsafe(32)
    path.write_text(value + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return value


class ChatSessionMap:
    """Map external UI chat IDs to durable AgentCore sessions."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        path = _state_dir(self.root) / "ui.sqlite3"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_sessions(
              external_id TEXT NOT NULL,
              agent_name TEXT NOT NULL,
              session_id TEXT NOT NULL,
              created_at REAL NOT NULL,
              updated_at REAL NOT NULL,
              PRIMARY KEY(external_id, agent_name)
            )
            """
        )
        self.db.commit()

    def get(self, external_id: str, agent_name: str) -> str | None:
        row = self.db.execute(
            "SELECT session_id FROM chat_sessions WHERE external_id=? AND agent_name=?",
            (external_id, agent_name),
        ).fetchone()
        return None if row is None else str(row[0])

    def put(self, external_id: str, agent_name: str, session_id: str) -> None:
        now = time.time()
        self.db.execute(
            """
            INSERT INTO chat_sessions(external_id,agent_name,session_id,created_at,updated_at)
            VALUES(?,?,?,?,?)
            ON CONFLICT(external_id,agent_name) DO UPDATE SET
              session_id=excluded.session_id, updated_at=excluded.updated_at
            """,
            (external_id, agent_name, session_id, now, now),
        )
        self.db.commit()


def _model_id(name: str) -> str:
    return f"agentcore/{name}"


def _agent_from_model(model: str) -> str:
    return model.split("/", 1)[1] if model.startswith("agentcore/") else model


def _latest_user(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            content = message.get("content", "")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts: list[str] = []
                for item in content:
                    if isinstance(item, dict) and item.get("type") in {"text", "input_text"}:
                        parts.append(str(item.get("text", "")))
                return "\n".join(parts)
            return str(content)
    return ""


def _external_chat_id(headers: Any, body: dict[str, Any]) -> str | None:
    for key in ("x-openwebui-chat-id", "x-chat-id", "x-agentcore-session"):
        value = headers.get(key)
        if value:
            return str(value)
    metadata = body.get("metadata")
    if isinstance(metadata, dict):
        for key in ("chat_id", "session_id", "conversation_id"):
            if metadata.get(key):
                return str(metadata[key])
    # Generic OpenAI clients can opt into continuity using the user field.
    if body.get("user"):
        return "user:" + str(body["user"])
    return None


def build_gateway_app(root: str | Path = ".", *, control_port: int = 8765):
    try:
        from fastapi import FastAPI, Header, HTTPException, Request
        from fastapi.responses import JSONResponse, Response, StreamingResponse
        # Route functions below are nested; future-annotations stores `Request` as a string,
        # so make it resolvable in the module globals for FastAPI/Pydantic.
        globals()["Request"] = Request
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError('Gateway requires `pip install "agent-core-sdk[ui]"`') from exc

    root = Path(root).expanduser().resolve()
    expected_key = ensure_gateway_key(root)
    sessions = ChatSessionMap(root)
    control_mcp_url = os.getenv("AGENTCORE_CONTROL_MCP_URL", "").strip() or f"http://127.0.0.1:{int(control_port)}/mcp"
    app = FastAPI(title="AgentCore OpenAI-Compatible Gateway", version="0.9.2")

    def authorize(authorization: str | None) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Authorization required")
        token = authorization[7:].strip()
        if not secrets.compare_digest(token, expected_key):
            raise HTTPException(status_code=401, detail="Invalid API key")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": "0.9.2", "agents": list_agents(root)}

    @app.get("/v1/models")
    def models(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        authorize(authorization)
        data = []
        now = int(time.time())
        for name in list_agents(root):
            profile = AgentProfile.load(root, name)
            data.append({
                "id": _model_id(name),
                "object": "model",
                "created": now,
                "owned_by": "agentcore",
                "name": profile.display_name,
                "agentcore": {"agent": name, "prompt_version": profile.prompt_version},
            })
        return {"object": "list", "data": data}

    @app.api_route("/control/mcp", methods=["GET", "POST", "DELETE"])
    async def control_mcp_proxy(request: Request, authorization: str | None = Header(default=None)):
        """Bearer-authenticated bridge to the loopback-only Control MCP.

        This lets Docker/Open WebUI reach the control plane without exposing the MCP server
        itself on a LAN-facing host socket.
        """
        authorize(authorization)
        import httpx
        body = await request.body()
        forwarded_headers = {
            k: v for k, v in request.headers.items()
            if k.lower() not in {"host", "content-length", "authorization", "connection"}
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.request(
                request.method,
                control_mcp_url,
                content=body,
                headers=forwarded_headers,
                params=dict(request.query_params),
            )
        passthrough = {}
        for key in ("content-type", "mcp-session-id", "cache-control"):
            if key in response.headers:
                passthrough[key] = response.headers[key]
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=passthrough,
        )

    @app.post("/v1/chat/completions")
    async def chat(request: Request, authorization: str | None = Header(default=None)):
        authorize(authorization)
        body = await request.json()
        model = str(body.get("model", ""))
        agent_name = _agent_from_model(model)
        if agent_name not in list_agents(root):
            raise HTTPException(status_code=404, detail=f"Unknown AgentCore agent/model: {model}")
        messages = list(body.get("messages") or [])
        user_input = _latest_user(messages)
        if not user_input:
            raise HTTPException(status_code=400, detail="No user message found")

        external_id = _external_chat_id(request.headers, body)
        session_id = sessions.get(external_id, agent_name) if external_id else None
        try:
            application = load_application(
                root,
                agent_name=agent_name,
                session_id=session_id,
                new_session=(session_id is None),
            )
        except KeyError:
            application = load_application(root, agent_name=agent_name, new_session=True)
        if external_id and not session_id:
            sessions.put(external_id, agent_name, application.project.session.id)

        # Utility tasks (titles/tags/followups) should not pollute durable agent memory.
        task = request.headers.get("x-openwebui-task")
        if task:
            output = application.router.providers[ModelRoute.SUMMARIZE].complete(
                system="Answer this Open WebUI utility request briefly. Do not act as the project agent.",
                messages=[{"role": "user", "content": user_input}],
                max_output_tokens=512,
            ).text
        else:
            output = application.kernel.run(user_input)

        created = int(time.time())
        completion_id = "chatcmpl-agentcore-" + hashlib.sha256(
            f"{created}:{agent_name}:{application.project.session.id}:{user_input}".encode()
        ).hexdigest()[:18]
        if bool(body.get("stream", False)):
            async def event_stream():
                first = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
                }
                yield "data: " + json.dumps(first, ensure_ascii=False) + "\n\n"
                # Kernel/provider is currently non-streaming; expose a standards-compatible SSE envelope.
                chunk = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": {"content": output}, "finish_reason": None}],
                }
                yield "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
                done = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                }
                yield "data: " + json.dumps(done, ensure_ascii=False) + "\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(event_stream(), media_type="text/event-stream")

        return JSONResponse({
            "id": completion_id,
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": output},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "agentcore": {"agent": agent_name, "session_id": application.project.session.id},
        })

    return app


def serve_gateway(root: str | Path = ".", *, host: str = "127.0.0.1", port: int = 8787, control_port: int = 8765) -> None:
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError('Gateway requires `pip install "agent-core-sdk[ui]"`') from exc
    uvicorn.run(build_gateway_app(root, control_port=control_port), host=host, port=port, log_level="info")
