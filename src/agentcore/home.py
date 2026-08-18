from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any


def agentcore_home() -> Path:
    """Return the managed Agent Core home.

    AGENTCORE_HOME is intentionally supported for CI, containers and isolated
    operator profiles. The default is ~/.agentcore.
    """
    value = os.environ.get("AGENTCORE_HOME")
    return Path(value).expanduser().resolve() if value else (Path.home() / ".agentcore").resolve()


@dataclass(frozen=True)
class GlobalProfile:
    name: str
    project: Path
    agent: str


class HomeRegistry:
    """Small global registry mapping friendly profile names to project agents.

    Project state stays project-scoped. This registry only removes the need for
    users to remember paths every time they launch the CLI.
    """

    def __init__(self, home: str | Path | None = None):
        self.home = Path(home).expanduser().resolve() if home else agentcore_home()
        self.path = self.home / "profiles.json"
        self.skills_dir = self.home / "skills"
        self.home.mkdir(parents=True, exist_ok=True)
        self.skills_dir.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "current": None, "profiles": {}}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        raw.setdefault("version", 1)
        raw.setdefault("current", None)
        raw.setdefault("profiles", {})
        return raw

    def _write(self, raw: dict[str, Any]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def register(self, name: str, project: str | Path, agent: str, *, use: bool = False) -> GlobalProfile:
        raw = self._read()
        profile = {"project": str(Path(project).expanduser().resolve()), "agent": str(agent)}
        raw["profiles"][name] = profile
        if use or not raw.get("current"):
            raw["current"] = name
        self._write(raw)
        return GlobalProfile(name=name, project=Path(profile["project"]), agent=str(agent))

    def remove(self, name: str) -> bool:
        raw = self._read()
        existed = name in raw["profiles"]
        raw["profiles"].pop(name, None)
        if raw.get("current") == name:
            raw["current"] = next(iter(sorted(raw["profiles"])), None)
        self._write(raw)
        return existed

    def use(self, name: str) -> GlobalProfile:
        raw = self._read()
        if name not in raw["profiles"]:
            raise KeyError(f"profile {name!r} is not registered; run `agentcore setup` or `agentcore profile add`")
        raw["current"] = name
        self._write(raw)
        return self.get(name)

    def get(self, name: str | None = None) -> GlobalProfile:
        raw = self._read()
        selected = name or raw.get("current")
        if not selected:
            raise KeyError("no Agent Core profile selected; run `agentcore setup`")
        value = raw["profiles"].get(selected)
        if value is None:
            raise KeyError(f"profile {selected!r} is not registered")
        return GlobalProfile(name=selected, project=Path(value["project"]).expanduser().resolve(), agent=str(value["agent"]))

    def list(self) -> list[GlobalProfile]:
        raw = self._read()
        return [
            GlobalProfile(name=name, project=Path(value["project"]).expanduser().resolve(), agent=str(value["agent"]))
            for name, value in sorted(raw["profiles"].items())
        ]

    @property
    def current_name(self) -> str | None:
        return self._read().get("current")
