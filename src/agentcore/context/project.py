from __future__ import annotations
import hashlib
from dataclasses import dataclass
from pathlib import Path
from agentcore.memory.store import MemoryStore, Session

@dataclass
class ProjectContext:
    root: Path
    project_id: str
    memory: MemoryStore
    session: Session

    @classmethod
    def open(
        cls,
        root: str | Path,
        state_dir: str | Path | None = None,
        *,
        session_id: str | None = None,
        new_session: bool = False,
    ) -> "ProjectContext":
        root = Path(root).resolve()
        pid = hashlib.sha256(str(root).encode()).hexdigest()[:20]
        state = Path(state_dir or (root / ".agentcore"))
        memory = MemoryStore(state / "memory.sqlite3")
        memory.ensure_project(pid, str(root))
        if session_id:
            session = memory.get_session(session_id)
            if session.project_id != pid:
                raise ValueError("session does not belong to this project")
        elif new_session:
            session = memory.create_session(pid)
        else:
            session = memory.latest_session(pid) or memory.create_session(pid)
        return cls(root=root, project_id=pid, memory=memory, session=session)

    def inject(self, source: str, content: str, *, priority: int=0, persistent: bool=True):
        self.memory.add_context(self.project_id, None if persistent else self.session.id, source, content, priority)

    @property
    def state_dir(self) -> Path:
        return Path(self.memory.path).parent

    def with_session(self, session_id: str) -> "ProjectContext":
        session = self.memory.get_session(session_id)
        if session.project_id != self.project_id:
            raise ValueError("session does not belong to this project")
        return ProjectContext(root=self.root, project_id=self.project_id, memory=self.memory, session=session)

    def new_child_session(self) -> "ProjectContext":
        """Create an isolated child session while sharing project-scoped memory/RAG state."""
        session = self.memory.create_session(self.project_id)
        return ProjectContext(root=self.root, project_id=self.project_id, memory=self.memory, session=session)
