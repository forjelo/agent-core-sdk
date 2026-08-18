from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import tomllib
from typing import Any

from .config import slugify


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if value is None:
        return '""'
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise TypeError(f"unsupported TOML value: {type(value).__name__}")


def _quote_key(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]+", value):
        return value
    return json.dumps(value, ensure_ascii=False)


@dataclass
class AgentProfile:
    root: Path
    name: str
    display_name: str
    system_prompt: str = "AGENT.md"
    prompt_version: str = "v001"
    skills: list[str] = field(default_factory=list)
    mcps: list[str] = field(default_factory=list)
    spawn: dict[str, Any] = field(default_factory=lambda: {
        "max_depth": 2,
        "max_children": 8,
        "max_concurrency": 4,
    })
    config: dict[str, Any] = field(default_factory=dict)

    @property
    def directory(self) -> Path:
        return self.root / "agents" / self.name

    @property
    def path(self) -> Path:
        return self.directory / "agent.toml"

    @property
    def system_prompt_path(self) -> Path:
        return self.directory / self.system_prompt

    def save(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        lines = [
            "# Agent Core SDK agent profile",
            "",
            "[agent]",
            f"name = {_toml_value(self.name)}",
            f"display_name = {_toml_value(self.display_name)}",
            f"system_prompt = {_toml_value(self.system_prompt)}",
            f"prompt_version = {_toml_value(self.prompt_version)}",
            f"skills = {_toml_value(self.skills)}",
            f"mcps = {_toml_value(self.mcps)}",
            "",
            "[spawn]",
            f"max_depth = {int(self.spawn.get('max_depth', 2))}",
            f"max_children = {int(self.spawn.get('max_children', 8))}",
            f"max_concurrency = {int(self.spawn.get('max_concurrency', 4))}",
            "",
            "[config]",
        ]
        for key in sorted(self.config):
            lines.append(f"{_quote_key(key)} = {_toml_value(self.config[key])}")
        lines.append("")
        self.path.write_text("\n".join(lines), encoding="utf-8")

    @classmethod
    def load(cls, root: str | Path, name: str) -> "AgentProfile":
        root = Path(root).resolve()
        name = slugify(name)
        path = root / "agents" / name / "agent.toml"
        if not path.exists():
            raise FileNotFoundError(f"agent {name!r} not found; run `agentcore agent create {name}`")
        with path.open("rb") as fh:
            raw = tomllib.load(fh)
        agent = raw.get("agent", {})
        spawn = raw.get("spawn", {})
        return cls(
            root=root,
            name=slugify(agent.get("name", name)),
            display_name=str(agent.get("display_name", agent.get("name", name))),
            system_prompt=str(agent.get("system_prompt", "AGENT.md")),
            prompt_version=str(agent.get("prompt_version", "v001")),
            skills=[str(v) for v in agent.get("skills", [])],
            mcps=[str(v) for v in agent.get("mcps", [])],
            spawn={
                "max_depth": int(spawn.get("max_depth", 2)),
                "max_children": int(spawn.get("max_children", 8)),
                "max_concurrency": int(spawn.get("max_concurrency", 4)),
            },
            config=dict(raw.get("config", {})),
        )


def list_agents(root: str | Path) -> list[str]:
    base = Path(root).resolve() / "agents"
    if not base.exists():
        return []
    return sorted(
        p.name for p in base.iterdir()
        if p.is_dir() and (p / "agent.toml").exists()
    )


def _project_default_from_config(root: Path) -> str | None:
    path = root / "agentcore.toml"
    if not path.exists():
        return None
    with path.open("rb") as fh:
        raw = tomllib.load(fh)
    value = raw.get("project", {}).get("default_agent")
    return None if value is None else slugify(str(value))


def resolve_agent_name(root: str | Path, name: str | None = None) -> str:
    root = Path(root).resolve()
    if name:
        return slugify(name)
    selected = _project_default_from_config(root)
    if selected and (root / "agents" / selected / "agent.toml").exists():
        return selected
    agents = list_agents(root)
    if len(agents) == 1:
        return agents[0]
    if not agents:
        raise FileNotFoundError("no agent profiles found; run `agentcore agent create <name>`")
    raise ValueError("multiple agents configured; pass `--agent <name>` or run `agentcore agent use <name>`")


def set_project_default_agent(root: str | Path, name: str) -> None:
    root = Path(root).resolve()
    name = slugify(name)
    path = root / "agentcore.toml"
    if not path.exists():
        raise FileNotFoundError(path)
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    project_idx = next((i for i, line in enumerate(lines) if line.strip() == "[project]"), None)
    if project_idx is None:
        lines = ["[project]", f"default_agent = {_toml_value(name)}", ""] + lines
    else:
        end = next((i for i in range(project_idx + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        found = False
        for i in range(project_idx + 1, end):
            if re.match(r"\s*default_agent\s*=", lines[i]):
                lines[i] = f"default_agent = {_toml_value(name)}"
                found = True
                break
        if not found:
            lines.insert(project_idx + 1, f"default_agent = {_toml_value(name)}")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def create_agent(
    root: str | Path,
    name: str,
    *,
    display_name: str | None = None,
    system_prompt_text: str | None = None,
    force: bool = False,
) -> AgentProfile:
    root = Path(root).resolve()
    name = slugify(name)
    directory = root / "agents" / name
    profile_path = directory / "agent.toml"
    if profile_path.exists() and not force:
        return AgentProfile.load(root, name)
    directory.mkdir(parents=True, exist_ok=True)
    prompt = directory / "AGENT.md"
    if system_prompt_text is None:
        system_prompt_text = (
            f"# {display_name or name}\n\n"
            "You are a specialist agent built on Agent Core SDK.\n"
            "Follow the skills, MCP boundaries, project context and policies configured for this agent.\n"
            "Never expose secret values; use SecretRef-based runtime injection.\n"
        )
    if force or not prompt.exists():
        prompt.write_text(system_prompt_text.rstrip() + "\n", encoding="utf-8")
    profile = AgentProfile(root=root, name=name, display_name=display_name or name, system_prompt="AGENT.md")
    profile.save()
    PromptHistory(root, name).ensure_initial()
    return profile


class PromptHistory:
    def __init__(self, root: str | Path, agent_name: str):
        self.root = Path(root).resolve()
        self.agent_name = slugify(agent_name)
        self.profile = AgentProfile.load(self.root, self.agent_name)
        self.agent_dir = self.profile.directory
        self.versions_dir = self.agent_dir / "prompts"
        self.index_path = self.versions_dir / "index.json"

    @staticmethod
    def _hash(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
            return list(raw.get("versions", []))
        except (json.JSONDecodeError, OSError):
            return []

    def _write_index(self, items: list[dict[str, Any]]) -> None:
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps({"versions": items}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def ensure_initial(self) -> str:
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        items = self._index()
        if items:
            return str(items[-1]["version"])
        text = self.profile.system_prompt_path.read_text(encoding="utf-8")
        version = "v001"
        (self.versions_dir / f"{version}.md").write_text(text, encoding="utf-8")
        items.append({
            "version": version,
            "sha256": self._hash(text),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "message": "initial prompt",
        })
        self._write_index(items)
        self.profile.prompt_version = version
        self.profile.save()
        return version

    def current_text(self) -> str:
        return self.profile.system_prompt_path.read_text(encoding="utf-8")

    def versions(self) -> list[dict[str, Any]]:
        self.ensure_initial()
        return self._index()

    def status(self) -> dict[str, Any]:
        items = self.versions()
        active_version = AgentProfile.load(self.root, self.agent_name).prompt_version
        active = next((item for item in items if item["version"] == active_version), items[-1])
        current_hash = self._hash(self.current_text())
        return {
            "agent": self.agent_name,
            "version": active["version"],
            "dirty": current_hash != active["sha256"],
            "current_sha256": current_hash,
            "version_sha256": active["sha256"],
        }

    def version(self, message: str = "", *, force: bool = False) -> tuple[str, bool]:
        items = self.versions()
        text = self.current_text()
        digest = self._hash(text)
        if items and items[-1]["sha256"] == digest and not force:
            return str(items[-1]["version"]), False
        numbers = [int(str(item["version"]).lstrip("v")) for item in items if str(item.get("version", "")).lstrip("v").isdigit()]
        version = f"v{(max(numbers) + 1 if numbers else 1):03d}"
        (self.versions_dir / f"{version}.md").write_text(text, encoding="utf-8")
        items.append({
            "version": version,
            "sha256": digest,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "message": message or "prompt update",
        })
        self._write_index(items)
        self.profile = AgentProfile.load(self.root, self.agent_name)
        self.profile.prompt_version = version
        self.profile.save()
        return version, True

    def show(self, version: str | None = None) -> str:
        if version is None or version in {"current", "working"}:
            return self.current_text()
        version = version if version.startswith("v") else f"v{int(version):03d}"
        path = self.versions_dir / f"{version}.md"
        if not path.exists():
            raise FileNotFoundError(f"prompt version {version} not found")
        return path.read_text(encoding="utf-8")

    def checkout(self, version: str) -> str:
        version = version if version.startswith("v") else f"v{int(version):03d}"
        source = self.versions_dir / f"{version}.md"
        if not source.exists():
            raise FileNotFoundError(f"prompt version {version} not found")
        shutil.copyfile(source, self.profile.system_prompt_path)
        self.profile = AgentProfile.load(self.root, self.agent_name)
        self.profile.prompt_version = version
        self.profile.save()
        return version


def clone_agent(root: str | Path, source: str, target: str, *, display_name: str | None = None) -> AgentProfile:
    root = Path(root).resolve()
    source = slugify(source)
    target = slugify(target)
    src = root / "agents" / source
    dst = root / "agents" / target
    if not (src / "agent.toml").exists():
        raise FileNotFoundError(f"agent {source!r} not found")
    if dst.exists():
        raise FileExistsError(f"agent {target!r} already exists")
    shutil.copytree(src, dst)
    profile = AgentProfile.load(root, target)
    profile.name = target
    profile.display_name = display_name or target
    profile.save()
    return profile


def delete_agent(root: str | Path, name: str) -> None:
    root = Path(root).resolve()
    name = slugify(name)
    agents = list_agents(root)
    if name not in agents:
        raise FileNotFoundError(f"agent {name!r} not found")
    if len(agents) <= 1:
        raise ValueError("refusing to delete the last agent in a project")
    shutil.rmtree(root / "agents" / name)
    current = _project_default_from_config(root)
    if current == name:
        set_project_default_agent(root, next(v for v in agents if v != name))


def rename_agent(root: str | Path, old: str, new: str) -> AgentProfile:
    root = Path(root).resolve()
    old = slugify(old)
    new = slugify(new)
    src = root / "agents" / old
    dst = root / "agents" / new
    if not (src / "agent.toml").exists():
        raise FileNotFoundError(f"agent {old!r} not found")
    if dst.exists():
        raise FileExistsError(f"agent {new!r} already exists")
    src.rename(dst)
    profile = AgentProfile.load(root, new)
    profile.name = new
    profile.save()
    if _project_default_from_config(root) == old:
        set_project_default_agent(root, new)
    return profile
