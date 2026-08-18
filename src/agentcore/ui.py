from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import time
from typing import Any

from agentcore.gateway import ensure_gateway_key


OPENWEBUI_IMAGE = os.environ.get("AGENTCORE_OPENWEBUI_IMAGE", "ghcr.io/open-webui/open-webui:main")
CONTAINER_NAME = "agentcore-open-webui"


def _state(root: Path) -> Path:
    path = root / ".agentcore" / "ui"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _json_path(root: Path) -> Path:
    return _state(root) / "state.json"


def _read_state(root: Path) -> dict[str, Any]:
    path = _json_path(root)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(root: Path, value: dict[str, Any]) -> None:
    _json_path(root).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _spawn(log: Path, args: list[str], *, cwd: Path) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    fh = log.open("ab", buffering=0)
    proc = subprocess.Popen(
        args,
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        stdout=fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
    return int(proc.pid)


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], text=True, capture_output=True, check=check)


def _container_running() -> bool:
    if shutil.which("docker") is None:
        return False
    result = _docker("inspect", "-f", "{{.State.Running}}", CONTAINER_NAME, check=False)
    return result.returncode == 0 and result.stdout.strip() == "true"


def ui_up(
    root: str | Path,
    *,
    web_port: int = 3000,
    gateway_port: int = 8787,
    control_port: int = 8765,
    pull: bool = False,
    allow_client_writes: bool = False,
) -> dict[str, Any]:
    root = Path(root).expanduser().resolve()
    if shutil.which("docker") is None:
        raise RuntimeError("Docker is required for `agentcore ui up`")
    gateway_key = ensure_gateway_key(root)
    state = _read_state(root)
    if not state.get("webui_secret"):
        state["webui_secret"] = secrets.token_hex(32)

    # Restart managed daemons when ports or write policy changed.
    config_changed = any([
        int(state.get("gateway_port", gateway_port)) != int(gateway_port),
        int(state.get("control_port", control_port)) != int(control_port),
        bool(state.get("allow_client_writes", False)) != bool(allow_client_writes),
    ])
    if config_changed:
        for key in ("gateway_pid", "control_pid"):
            pid = state.get(key)
            if _pid_alive(pid):
                try:
                    os.killpg(int(pid), signal.SIGTERM)
                except OSError:
                    try:
                        os.kill(int(pid), signal.SIGTERM)
                    except OSError:
                        pass
            state[key] = None

    if not _pid_alive(state.get("gateway_pid")):
        state["gateway_pid"] = _spawn(
            _state(root) / "gateway.log",
            [sys.executable, "-m", "agentcore.gateway_server", "--path", str(root), "--host", "0.0.0.0", "--port", str(gateway_port), "--control-port", str(control_port)],
            cwd=root,
        )
    # Control MCP remains read/propose/evaluate by default. It binds to all interfaces so
    # Docker Desktop can reach it; do not expose this host port through your router/firewall.
    if not _pid_alive(state.get("control_pid")):
        state["control_pid"] = _spawn(
            _state(root) / "control.log",
            [sys.executable, "-m", "agentcore", "control", "serve", "--path", str(root), "--transport", "streamable-http", "--host", "127.0.0.1", "--port", str(control_port)] + (["--allow-client-writes"] if allow_client_writes else []),
            cwd=root,
        )

    if pull:
        _docker("pull", OPENWEBUI_IMAGE)
    _docker("rm", "-f", CONTAINER_NAME, check=False)
    headers = {
        "X-OpenWebUI-Chat-Id": "{{CHAT_ID}}",
        "X-OpenWebUI-Message-Id": "{{MESSAGE_ID}}",
        "X-OpenWebUI-User-Message-Id": "{{USER_MESSAGE_ID}}",
        "X-OpenWebUI-User-Message-Parent-Id": "{{USER_MESSAGE_PARENT_ID}}",
        "X-OpenWebUI-Task": "{{TASK}}",
    }
    api_configs = json.dumps({"0": {"enable": True, "headers": headers, "tags": ["agentcore"]}})
    run = _docker(
        "run", "-d",
        "--name", CONTAINER_NAME,
        "--restart", "unless-stopped",
        "--add-host=host.docker.internal:host-gateway",
        "-p", f"{web_port}:8080",
        "-v", "agentcore-open-webui:/app/backend/data",
        "-e", f"WEBUI_SECRET_KEY={state['webui_secret']}",
        "-e", "ENABLE_OPENAI_API=true",
        "-e", f"OPENAI_API_BASE_URL=http://host.docker.internal:{gateway_port}/v1",
        "-e", f"OPENAI_API_KEY={gateway_key}",
        "-e", f"OPENAI_API_CONFIGS={api_configs}",
        "-e", "ENABLE_FORWARD_USER_INFO_HEADERS=true",
        OPENWEBUI_IMAGE,
    )
    state.update({
        "root": str(root),
        "web_port": web_port,
        "gateway_port": gateway_port,
        "control_port": control_port,
        "container_id": run.stdout.strip(),
        "started_at": time.time(),
        "allow_client_writes": bool(allow_client_writes),
    })
    _write_state(root, state)
    return ui_status(root)


def ui_down(root: str | Path) -> dict[str, Any]:
    root = Path(root).expanduser().resolve()
    state = _read_state(root)
    if shutil.which("docker"):
        _docker("rm", "-f", CONTAINER_NAME, check=False)
    for key in ("gateway_pid", "control_pid"):
        pid = state.get(key)
        if _pid_alive(pid):
            try:
                os.killpg(int(pid), signal.SIGTERM)
            except OSError:
                try:
                    os.kill(int(pid), signal.SIGTERM)
                except OSError:
                    pass
    state["gateway_pid"] = None
    state["control_pid"] = None
    _write_state(root, state)
    return ui_status(root)


def ui_status(root: str | Path) -> dict[str, Any]:
    root = Path(root).expanduser().resolve()
    state = _read_state(root)
    web_port = int(state.get("web_port", 3000))
    gateway_port = int(state.get("gateway_port", 8787))
    control_port = int(state.get("control_port", 8765))
    return {
        "root": str(root),
        "open_webui": _container_running(),
        "gateway": _pid_alive(state.get("gateway_pid")),
        "control_mcp": _pid_alive(state.get("control_pid")),
        "web_url": f"http://localhost:{web_port}",
        "gateway_url": f"http://localhost:{gateway_port}/v1",
        "control_mcp_url_for_openwebui": f"http://host.docker.internal:{gateway_port}/control/mcp",
        "control_note": "Add once in Open WebUI: Admin Settings -> External Tools -> MCP (Streamable HTTP), using Bearer auth with the AgentCore gateway key.",
        "client_writes": bool(state.get("allow_client_writes", False)),
    }
