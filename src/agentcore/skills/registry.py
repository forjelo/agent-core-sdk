from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import re
import yaml


@dataclass(frozen=True)
class Skill:
    name: str
    version: str
    description: str
    instructions: str
    metadata: dict


class SkillRegistry:
    """Discover versioned YAML skills and zero-registration SKILL.md skills.

    A directory such as `skills/research/SKILL.md` is immediately discoverable.
    Existing v0.6 layouts (`skills/research/v001.yaml`) remain supported.
    """

    def __init__(self, root: str | Path | Iterable[str | Path]):
        if isinstance(root, (str, Path)):
            roots = [Path(root)]
        else:
            roots = [Path(item) for item in root]
        self.roots = roots
        self.root = roots[0]

    def _dirs(self, name: str) -> list[Path]:
        return [root / name for root in self.roots]

    def list_names(self) -> list[str]:
        names: set[str] = set()
        for root in self.roots:
            if not root.exists():
                continue
            for p in root.iterdir():
                if not p.is_dir():
                    continue
                if (p / "SKILL.md").exists() or list(p.glob("*.yaml")) or list(p.glob("*.yml")):
                    names.add(p.name)
        return sorted(names)

    def search(self, query: str) -> list[Skill]:
        q = query.lower().strip()
        results: list[Skill] = []
        for name in self.list_names():
            try:
                skill = self.load(name)
            except Exception:
                continue
            haystack = f"{skill.name}\n{skill.description}\n{skill.instructions}".lower()
            if q in haystack:
                results.append(skill)
        return results

    def versions(self, name: str) -> list[str]:
        versions: set[str] = set()
        for base in self._dirs(name):
            if (base / "SKILL.md").exists():
                versions.add("markdown")
            versions.update(p.stem for p in base.glob("*.yaml"))
            versions.update(p.stem for p in base.glob("*.yml"))
        return sorted(versions)

    def exists(self, name: str, version: str = "latest") -> bool:
        for base in self._dirs(name):
            if version in {"latest", "markdown"} and (base / "SKILL.md").exists():
                return True
            if version == "latest" and (list(base.glob("*.yaml")) or list(base.glob("*.yml"))):
                return True
            if (base / f"{version}.yaml").exists() or (base / f"{version}.yml").exists():
                return True
        return False

    @staticmethod
    def _load_markdown(path: Path, default_name: str) -> Skill:
        text = path.read_text(encoding="utf-8")
        metadata: dict = {}
        body = text
        if text.startswith("---\n"):
            match = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
            if match:
                metadata = yaml.safe_load(match.group(1)) or {}
                body = match.group(2)
        name = str(metadata.get("name") or default_name)
        version = str(metadata.get("version") or "markdown")
        description = str(metadata.get("description") or "")
        if not description:
            for line in body.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    description = line[:240]
                    break
        return Skill(
            name=name,
            version=version,
            description=description,
            instructions=body.strip(),
            metadata={k: v for k, v in metadata.items() if k not in {"name", "version", "description"}},
        )

    def load(self, name: str, version: str = "latest") -> Skill:
        for base in self._dirs(name):
            md = base / "SKILL.md"
            if version in {"latest", "markdown"} and md.exists():
                return self._load_markdown(md, name)

            files = sorted(list(base.glob("*.yaml")) + list(base.glob("*.yml")))
            if version == "latest":
                if not files:
                    continue
                path = files[-1]
            else:
                candidates = [base / f"{version}.yaml", base / f"{version}.yml"]
                path = next((p for p in candidates if p.exists()), None)
                if path is None:
                    continue
            d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            return Skill(
                name=d.get("name", name),
                version=str(d.get("version", path.stem)),
                description=d.get("description", ""),
                instructions=d.get("instructions", ""),
                metadata=d.get("metadata", {}),
            )
        raise FileNotFoundError(f"skill {name!r} version {version!r} not found")
