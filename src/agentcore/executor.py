from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import httpx

from agentcore.router import LLMRouter, ModelRoute, RoutePolicy
from agentcore.router.providers import OpenAICompatibleAdapter, GeminiAdapter, AnthropicAdapter


ROUTER_KEYS = {"router", "providers", "policies"}


def sanitized_router_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return only non-secret router/provider policy config safe to send to a worker.

    Provider `secret` fields are secret *names/references*, never values. Arbitrary project,
    Vault, MCP, memory and filesystem config is intentionally excluded.
    """
    out: dict[str, Any] = {}
    for key in ROUTER_KEYS:
        value = config.get(key)
        if isinstance(value, dict):
            out[key] = json.loads(json.dumps(value, default=str))
    return out


def _policy(raw: dict[str, Any] | None) -> RoutePolicy:
    raw = raw or {}
    return RoutePolicy(
        max_calls_per_minute=raw.get("max_calls_per_minute"),
        max_calls_per_day=raw.get("max_calls_per_day"),
        max_output_tokens=raw.get("max_output_tokens"),
        daily_reset_timezone=raw.get("daily_reset_timezone", "UTC"),
    )


def _provider(config: dict[str, Any], name: str):
    p = (config.get("providers") or {}).get(name)
    if not p:
        raise KeyError(f"provider {name!r} missing from executor config")
    kind = p.get("kind")
    secret_name = p.get("secret")
    if kind == "gemini":
        return GeminiAdapter(
            model=p.get("model", GeminiAdapter.DEFAULT_MODEL),
            api_key_env=p.get("api_key_env", secret_name or "GEMINI_API_KEY"),
            google_search=bool(p.get("google_search", False)),
            timeout=float(p.get("timeout", 120.0)),
        )
    if kind == "anthropic":
        return AnthropicAdapter(
            model=p.get("model", "claude-fable-5"),
            api_key_env=p.get("api_key_env", secret_name or "ANTHROPIC_API_KEY"),
            timeout=float(p.get("timeout", 300.0)),
        )
    if kind == "openai_compatible":
        return OpenAICompatibleAdapter(
            name=p.get("name", name),
            model=p["model"],
            base_url=p["base_url"],
            api_key_env=p.get("api_key_env", secret_name or f"{name.upper()}_API_KEY"),
            timeout=float(p.get("timeout", 120.0)),
        )
    raise ValueError(f"unsupported provider kind: {kind!r}")


def build_stateless_router(config: dict[str, Any], *, state_path: str | Path) -> LLMRouter:
    routes = config.get("router") or {}
    policies_cfg = config.get("policies") or {}
    names = {
        ModelRoute.SUMMARIZE: routes.get("summarize", "deepseek"),
        ModelRoute.RESEARCH: routes.get("research", "gemini"),
        ModelRoute.RUNTIME: routes.get("runtime", "kimi"),
        ModelRoute.ARCHITECTURE: routes.get("architecture", "fable"),
    }
    return LLMRouter(
        summarize=_provider(config, names[ModelRoute.SUMMARIZE]),
        research=_provider(config, names[ModelRoute.RESEARCH]),
        runtime=_provider(config, names[ModelRoute.RUNTIME]),
        architecture=_provider(config, names[ModelRoute.ARCHITECTURE]),
        state_path=state_path,
        policies={
            ModelRoute.SUMMARIZE: _policy(policies_cfg.get("summarize")),
            ModelRoute.RESEARCH: _policy(policies_cfg.get("research")),
            ModelRoute.RUNTIME: _policy(policies_cfg.get("runtime")),
            ModelRoute.ARCHITECTURE: _policy(policies_cfg.get("architecture")),
        },
    )


class RemoteModelAdapter:
    """Execute selected semantic LLM routes on a stateless remote AgentCore worker.

    Durable memory/RAG/session state stays on the caller. Only the already-built execution
    context plus non-secret router config crosses the worker boundary. If the Spot worker
    disappears, calls fall back to the local router unless `fallback_local=False`.
    """

    def __init__(
        self,
        local_router: LLMRouter,
        *,
        url: str,
        token: str | None = None,
        config: dict[str, Any] | None = None,
        allowed_routes: set[ModelRoute] | None = None,
        timeout: float = 360.0,
        fallback_local: bool = True,
    ):
        self.local_router = local_router
        self.url = url.rstrip("/")
        self.token = token
        self.config = sanitized_router_config(config or {})
        self.allowed_routes = allowed_routes or {ModelRoute.RUNTIME, ModelRoute.SUMMARIZE, ModelRoute.RESEARCH}
        self.timeout = timeout
        self.fallback_local = fallback_local

    def _remote(self, route: ModelRoute, *, system: str, messages: list[dict[str, str]], context: dict[str, Any]) -> str:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        response = httpx.post(
            f"{self.url}/v1/execute",
            headers=headers,
            json={
                "route": route.value,
                "system": system,
                "messages": messages,
                "context": context,
                "router_config": self.config,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        data = response.json()
        return str(data["output"])

    def complete_on(self, route: ModelRoute | str, *, system: str, messages: list[dict[str, str]], context: dict[str, Any]) -> str:
        route = ModelRoute(route)
        if route not in self.allowed_routes:
            return self.local_router.complete_on(route, system=system, messages=messages, context=context)
        try:
            return self._remote(route, system=system, messages=messages, context=context)
        except (httpx.HTTPError, OSError, KeyError, ValueError):
            if not self.fallback_local:
                raise
            return self.local_router.complete_on(route, system=system, messages=messages, context=context)

    def complete(self, *, system: str, messages: list[dict[str, str]], context: dict[str, Any]) -> str:
        return self.complete_on(ModelRoute.RUNTIME, system=system, messages=messages, context=context)

    def bind_route(self, route: ModelRoute | str) -> "RoutedRemoteModelAdapter":
        return RoutedRemoteModelAdapter(self, ModelRoute(route))


class RoutedRemoteModelAdapter:
    def __init__(self, remote: RemoteModelAdapter, route: ModelRoute):
        self.remote = remote
        self.route = route

    def complete(self, *, system: str, messages: list[dict[str, str]], context: dict[str, Any]) -> str:
        return self.remote.complete_on(self.route, system=system, messages=messages, context=context)

    def bind_route(self, route: ModelRoute | str) -> "RoutedRemoteModelAdapter":
        return RoutedRemoteModelAdapter(self.remote, ModelRoute(route))


def build_executor_app(*, token: str | None = None, state_dir: str | Path = "/tmp/agentcore-executor"):
    try:
        from fastapi import FastAPI, Header, HTTPException, Request
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError('Executor requires `pip install "agent-core-sdk[ui]"`') from exc

    globals()["Request"] = Request
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    expected = token if token is not None else os.getenv("AGENTCORE_EXECUTOR_TOKEN")
    app = FastAPI(title="AgentCore Stateless Executor", version="0.9.2")

    def authorize(authorization: str | None) -> None:
        if not expected:
            return
        if not authorization or authorization != f"Bearer {expected}":
            raise HTTPException(status_code=401, detail="Invalid executor token")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": "0.9.2", "mode": "stateless-executor"}

    @app.post("/v1/execute")
    async def execute(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        authorize(authorization)
        body = await request.json()
        route = ModelRoute(str(body.get("route", ModelRoute.RUNTIME.value)))
        config = dict(body.get("router_config") or {})
        digest = hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()[:16]
        router = build_stateless_router(config, state_path=state_dir / f"usage-{digest}.sqlite3")
        output = router.complete_on(
            route,
            system=str(body.get("system", "")),
            messages=list(body.get("messages") or []),
            context=dict(body.get("context") or {}),
        )
        return {"output": output, "route": route.value, "worker": os.getenv("HOSTNAME", "executor")}

    return app


def serve_executor(*, host: str = "0.0.0.0", port: int = 8790, token: str | None = None) -> None:
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError('Executor requires `pip install "agent-core-sdk[ui]"`') from exc
    uvicorn.run(build_executor_app(token=token), host=host, port=port, log_level="info")
