from __future__ import annotations
from pathlib import Path
import hashlib

class PromptRegistry:
    def __init__(self, root: str | Path): self.root=Path(root)
    def get(self, name: str, version: str="latest") -> str:
        base=self.root/name
        if version=="latest":
            files=sorted(base.glob("*.md"))
            if not files: raise FileNotFoundError(name)
            path=files[-1]
        else: path=base/f"{version}.md"
        return path.read_text(encoding="utf-8")
    def fingerprint(self, name: str, version: str="latest") -> str:
        return hashlib.sha256(self.get(name,version).encode()).hexdigest()
