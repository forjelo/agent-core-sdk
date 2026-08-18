from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import tomllib
from typing import Any


DEFAULT_CONFIG = {
    "project": {"name": "agent", "default_agent": "agent", "state_dir": ".agentcore"},
    "vault": {"keyring_id": "agent"},
    "features": {"rag": True, "playwright": True, "mcp": True},
    "router": {
        "summarize": "deepseek",
        "research": "gemini",
        "runtime": "kimi",
        "architecture": "fable",
    },
}


def slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "-", value.strip()).strip("-")
    return value or "agent"


def package_name(value: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_]+", "_", value.strip()).strip("_").lower()
    if not name:
        name = "agent"
    if name[0].isdigit():
        name = f"agent_{name}"
    return name


def load_config(root: str | Path = ".") -> dict[str, Any]:
    root = Path(root).resolve()
    path = root / "agentcore.toml"
    if not path.exists():
        raise FileNotFoundError(f"agentcore.toml not found in {root}; run `agentcore init .`")
    with path.open("rb") as fh:
        return tomllib.load(fh)


def config_path(root: str | Path = ".") -> Path:
    return Path(root).resolve() / "agentcore.toml"
