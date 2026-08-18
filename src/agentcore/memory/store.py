from __future__ import annotations
import json, sqlite3, threading, time, uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

@dataclass(frozen=True)
class Session:
    id: str
    project_id: str
    created_at: float

class MemoryStore:
    """SQLite WAL memory with durable project/session isolation."""
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def _migrate(self):
        self._db.executescript('''
        CREATE TABLE IF NOT EXISTS projects(
          id TEXT PRIMARY KEY, root TEXT NOT NULL, metadata_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions(
          id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
          created_at REAL NOT NULL, closed_at REAL
        );
        CREATE TABLE IF NOT EXISTS memories(
          id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, session_id TEXT,
          kind TEXT NOT NULL, content TEXT NOT NULL, metadata_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mem_project_session ON memories(project_id, session_id, created_at);
        CREATE TABLE IF NOT EXISTS context_items(
          id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, session_id TEXT,
          source TEXT NOT NULL, content TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0,
          metadata_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_relations(
          child_session_id TEXT PRIMARY KEY,
          project_id TEXT NOT NULL,
          parent_session_id TEXT NOT NULL,
          role TEXT NOT NULL,
          objective TEXT NOT NULL,
          route TEXT,
          budget_json TEXT NOT NULL DEFAULT '{}',
          depth INTEGER NOT NULL DEFAULT 1,
          created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_agent_rel_parent
          ON agent_relations(project_id,parent_session_id,created_at);
        CREATE TABLE IF NOT EXISTS agent_usage(
          project_id TEXT NOT NULL,
          session_id TEXT NOT NULL,
          requests INTEGER NOT NULL DEFAULT 0,
          tokens INTEGER NOT NULL DEFAULT 0,
          usd REAL NOT NULL DEFAULT 0,
          updated_at REAL NOT NULL,
          PRIMARY KEY(project_id,session_id)
        );
        ''')
        self._db.commit()

    def ensure_project(self, project_id: str, root: str, metadata: dict[str, Any] | None = None):
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO projects(id,root,metadata_json,created_at) VALUES(?,?,?,?)",
                (project_id, root, json.dumps(metadata or {}), time.time()),
            )
            self._db.commit()

    def create_session(self, project_id: str) -> Session:
        sid, now = str(uuid.uuid4()), time.time()
        with self._lock:
            self._db.execute("INSERT INTO sessions(id,project_id,created_at) VALUES(?,?,?)", (sid, project_id, now))
            self._db.commit()
        return Session(sid, project_id, now)

    def get_session(self, session_id: str) -> Session:
        with self._lock:
            row = self._db.execute("SELECT id,project_id,created_at FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not row:
                raise KeyError(session_id)
            return Session(row["id"], row["project_id"], row["created_at"])

    def list_sessions(self, project_id: str, *, include_children: bool = True, limit: int = 100) -> list[dict[str, Any]]:
        sql = "SELECT id,project_id,created_at,closed_at FROM sessions WHERE project_id=?"
        args: list[Any] = [project_id]
        if not include_children:
            sql += " AND id NOT IN (SELECT child_session_id FROM agent_relations WHERE project_id=?)"
            args.append(project_id)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    def latest_session(self, project_id: str) -> Session | None:
        with self._lock:
            row = self._db.execute(
                """
                SELECT id,project_id,created_at FROM sessions
                WHERE project_id=? AND closed_at IS NULL
                  AND id NOT IN (SELECT child_session_id FROM agent_relations WHERE project_id=?)
                ORDER BY created_at DESC LIMIT 1
                """,
                (project_id, project_id),
            ).fetchone()
            return None if row is None else Session(row["id"], row["project_id"], row["created_at"])

    def append(self, project_id: str, session_id: str | None, kind: str, content: str, metadata: dict[str,Any] | None=None) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO memories(project_id,session_id,kind,content,metadata_json,created_at) VALUES(?,?,?,?,?,?)",
                (project_id, session_id, kind, content, json.dumps(metadata or {}), time.time()),
            )
            self._db.commit(); return int(cur.lastrowid)

    def add_context(self, project_id: str, session_id: str | None, source: str, content: str, priority: int=0, metadata: dict[str,Any] | None=None):
        with self._lock:
            self._db.execute(
                "INSERT INTO context_items(project_id,session_id,source,content,priority,metadata_json,created_at) VALUES(?,?,?,?,?,?,?)",
                (project_id, session_id, source, content, priority, json.dumps(metadata or {}), time.time()),
            ); self._db.commit()

    def recent(self, project_id: str, session_id: str | None=None, limit: int=50) -> list[dict[str,Any]]:
        sql = "SELECT * FROM memories WHERE project_id=?"; args: list[Any] = [project_id]
        if session_id:
            sql += " AND session_id=?"; args.append(session_id)
        sql += " ORDER BY created_at DESC LIMIT ?"; args.append(limit)
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    def context(self, project_id: str, session_id: str | None=None, limit: int=100) -> list[dict[str,Any]]:
        sql = "SELECT * FROM context_items WHERE project_id=? AND (session_id IS NULL OR session_id=?) ORDER BY priority DESC, created_at DESC LIMIT ?"
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, (project_id, session_id, limit))]

    def register_agent_relation(
        self,
        *,
        project_id: str,
        parent_session_id: str,
        child_session_id: str,
        role: str,
        objective: str,
        route: str | None = None,
        budget: dict[str, Any] | None = None,
        depth: int = 1,
    ) -> None:
        with self._lock:
            self._db.execute(
                """
                INSERT OR REPLACE INTO agent_relations(
                  child_session_id,project_id,parent_session_id,role,objective,route,budget_json,depth,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (child_session_id, project_id, parent_session_id, role, objective, route,
                 json.dumps(budget or {}), int(depth), time.time()),
            )
            self._db.commit()

    def count_agent_children(self, project_id: str, parent_session_id: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM agent_relations WHERE project_id=? AND parent_session_id=?",
                (project_id, parent_session_id),
            ).fetchone()
            return int(row[0])

    def agent_children(self, project_id: str, parent_session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                """
                SELECT * FROM agent_relations
                WHERE project_id=? AND parent_session_id=?
                ORDER BY created_at ASC
                """,
                (project_id, parent_session_id),
            )
            return [dict(r) for r in rows]

    def agent_usage(self, project_id: str, session_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT requests,tokens,usd FROM agent_usage WHERE project_id=? AND session_id=?",
                (project_id, session_id),
            ).fetchone()
            if row is None:
                return {"requests": 0, "tokens": 0, "usd": 0.0}
            return {"requests": int(row["requests"]), "tokens": int(row["tokens"]), "usd": float(row["usd"])}

    def add_agent_usage(
        self, project_id: str, session_id: str, *, requests: int = 0, tokens: int = 0, usd: float = 0.0
    ) -> dict[str, Any]:
        with self._lock:
            self._db.execute(
                """
                INSERT INTO agent_usage(project_id,session_id,requests,tokens,usd,updated_at)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(project_id,session_id) DO UPDATE SET
                  requests=requests+excluded.requests,
                  tokens=tokens+excluded.tokens,
                  usd=usd+excluded.usd,
                  updated_at=excluded.updated_at
                """,
                (project_id, session_id, int(requests), int(tokens), float(usd), time.time()),
            )
            self._db.commit()
        return self.agent_usage(project_id, session_id)

