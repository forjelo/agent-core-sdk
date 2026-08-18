from __future__ import annotations

import json
from pathlib import Path
import tomllib
from typing import Any


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise TypeError(type(value).__name__)


def load_mcp_servers(root: str | Path, legacy: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    root = Path(root).resolve()
    path = root / "mcp" / "servers.toml"
    servers: dict[str, dict[str, Any]] = {}
    if path.exists():
        with path.open("rb") as fh:
            servers.update({str(k): dict(v) for k, v in tomllib.load(fh).get("servers", {}).items()})
    for name, config in (legacy or {}).items():
        servers.setdefault(str(name), dict(config))
    return servers


def save_mcp_servers(root: str | Path, servers: dict[str, dict[str, Any]]) -> Path:
    root = Path(root).resolve()
    path = root / "mcp" / "servers.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Shared MCP server definitions. Agents opt into these by name.", ""]
    for name in sorted(servers):
        lines.append(f"[servers.{name}]")
        for key, value in servers[name].items():
            if value is None:
                continue
            lines.append(f"{key} = {_toml_value(value)}")
        lines.append("")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return path
