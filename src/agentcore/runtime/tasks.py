from __future__ import annotations

import json
import sqlite3
import threading
import time
import traceback
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RETRYING = "retrying"


class TaskCancelled(RuntimeError):
    pass


class TaskTimeout(RuntimeError):
    pass


@dataclass(frozen=True)
class TaskRecord:
    id: str
    project_id: str
    session_id: str | None
    kind: str
    payload: dict[str, Any]
    status: TaskStatus
    attempts: int
    max_retries: int
    timeout_seconds: float | None
    result: Any | None
    error: str | None
    created_at: float
    started_at: float | None
    completed_at: float | None


class TaskStore:
    """Durable SQLite-WAL queue for generic background work.

    The store persists *what* should run (kind + JSON payload), not Python callables.
    Applications register handlers for kinds when a scheduler starts, which makes queued
    work recoverable after a process restart.
    """

    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._migrate()

    def _migrate(self) -> None:
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS background_tasks(
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL,
              session_id TEXT,
              kind TEXT NOT NULL,
              payload_json TEXT NOT NULL DEFAULT '{}',
              status TEXT NOT NULL,
              attempts INTEGER NOT NULL DEFAULT 0,
              max_retries INTEGER NOT NULL DEFAULT 0,
              timeout_seconds REAL,
              result_json TEXT,
              error TEXT,
              created_at REAL NOT NULL,
              started_at REAL,
              completed_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_tasks_status_created
              ON background_tasks(status, created_at);
            CREATE INDEX IF NOT EXISTS idx_tasks_project_session
              ON background_tasks(project_id, session_id, created_at);
            """
        )
        self._db.commit()

    @staticmethod
    def _decode(row: sqlite3.Row) -> TaskRecord:
        return TaskRecord(
            id=row["id"],
            project_id=row["project_id"],
            session_id=row["session_id"],
            kind=row["kind"],
            payload=json.loads(row["payload_json"] or "{}"),
            status=TaskStatus(row["status"]),
            attempts=int(row["attempts"]),
            max_retries=int(row["max_retries"]),
            timeout_seconds=row["timeout_seconds"],
            result=None if row["result_json"] is None else json.loads(row["result_json"]),
            error=row["error"],
            created_at=float(row["created_at"]),
            started_at=row["started_at"],
            completed_at=row["completed_at"],
        )

    def create(
        self,
        *,
        project_id: str,
        session_id: str | None,
        kind: str,
        payload: dict[str, Any] | None = None,
        max_retries: int = 0,
        timeout_seconds: float | None = None,
    ) -> TaskRecord:
        task_id = str(uuid.uuid4())
        now = time.time()
        with self._lock:
            self._db.execute(
                """
                INSERT INTO background_tasks(
                  id,project_id,session_id,kind,payload_json,status,attempts,
                  max_retries,timeout_seconds,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    task_id,
                    project_id,
                    session_id,
                    kind,
                    json.dumps(payload or {}, ensure_ascii=False, default=str),
                    TaskStatus.QUEUED.value,
                    0,
                    max(0, int(max_retries)),
                    timeout_seconds,
                    now,
                ),
            )
            self._db.commit()
        return self.get(task_id)

    def get(self, task_id: str) -> TaskRecord:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM background_tasks WHERE id=?", (task_id,)
            ).fetchone()
            if row is None:
                raise KeyError(task_id)
            return self._decode(row)

    def list(
        self,
        *,
        project_id: str | None = None,
        session_id: str | None = None,
        status: TaskStatus | None = None,
        limit: int = 100,
    ) -> list[TaskRecord]:
        sql = "SELECT * FROM background_tasks WHERE 1=1"
        args: list[Any] = []
        if project_id is not None:
            sql += " AND project_id=?"
            args.append(project_id)
        if session_id is not None:
            sql += " AND session_id=?"
            args.append(session_id)
        if status is not None:
            sql += " AND status=?"
            args.append(status.value)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            return [self._decode(row) for row in self._db.execute(sql, args)]

    def recover_interrupted(self) -> int:
        """Move tasks left RUNNING by a dead process back to QUEUED."""
        with self._lock:
            cur = self._db.execute(
                """
                UPDATE background_tasks
                SET status=?, started_at=NULL, error=COALESCE(error,'') || ?
                WHERE status=?
                """,
                (
                    TaskStatus.QUEUED.value,
                    "\nrecovered after interrupted runtime",
                    TaskStatus.RUNNING.value,
                ),
            )
            self._db.commit()
            return int(cur.rowcount)

    def claim_next(self, *, kinds: set[str] | None = None) -> TaskRecord | None:
        """Atomically claim the oldest queued task for a registered handler kind."""
        with self._lock:
            sql = "SELECT id FROM background_tasks WHERE status=?"
            args: list[Any] = [TaskStatus.QUEUED.value]
            if kinds is not None:
                if not kinds:
                    return None
                placeholders = ",".join("?" for _ in kinds)
                sql += f" AND kind IN ({placeholders})"
                args.extend(sorted(kinds))
            sql += " ORDER BY created_at ASC LIMIT 1"
            row = self._db.execute(sql, args).fetchone()
            if row is None:
                return None
            now = time.time()
            cur = self._db.execute(
                """
                UPDATE background_tasks
                SET status=?, started_at=?, attempts=attempts+1, error=NULL
                WHERE id=? AND status=?
                """,
                (
                    TaskStatus.RUNNING.value,
                    now,
                    row["id"],
                    TaskStatus.QUEUED.value,
                ),
            )
            self._db.commit()
            if cur.rowcount != 1:
                return None
            return self.get(row["id"])

    def complete(self, task_id: str, result: Any) -> None:
        with self._lock:
            self._db.execute(
                """
                UPDATE background_tasks
                SET status=?, result_json=?, completed_at=?
                WHERE id=?
                """,
                (
                    TaskStatus.COMPLETED.value,
                    json.dumps(result, ensure_ascii=False, default=str),
                    time.time(),
                    task_id,
                ),
            )
            self._db.commit()

    def fail(self, task_id: str, error: str) -> TaskStatus:
        with self._lock:
            row = self._db.execute(
                "SELECT attempts,max_retries FROM background_tasks WHERE id=?", (task_id,)
            ).fetchone()
            if row is None:
                raise KeyError(task_id)
            retry = int(row["attempts"]) <= int(row["max_retries"])
            status = TaskStatus.QUEUED if retry else TaskStatus.FAILED
            self._db.execute(
                """
                UPDATE background_tasks
                SET status=?, error=?, started_at=NULL, completed_at=?
                WHERE id=?
                """,
                (
                    status.value,
                    error,
                    None if retry else time.time(),
                    task_id,
                ),
            )
            self._db.commit()
            return status

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            cur = self._db.execute(
                """
                UPDATE background_tasks
                SET status=?, completed_at=?
                WHERE id=? AND status IN (?,?)
                """,
                (
                    TaskStatus.CANCELLED.value,
                    time.time(),
                    task_id,
                    TaskStatus.QUEUED.value,
                    TaskStatus.RUNNING.value,
                ),
            )
            self._db.commit()
            return cur.rowcount == 1


@dataclass
class TaskContext:
    store: TaskStore
    record: TaskRecord

    @property
    def task_id(self) -> str:
        return self.record.id

    def checkpoint(self) -> None:
        """Cooperative cancellation/timeout checkpoint for long-running handlers."""
        current = self.store.get(self.record.id)
        if current.status == TaskStatus.CANCELLED:
            raise TaskCancelled(current.id)
        if current.timeout_seconds is not None and current.started_at is not None:
            if time.time() - float(current.started_at) > float(current.timeout_seconds):
                raise TaskTimeout(current.id)


TaskHandler = Callable[[dict[str, Any], TaskContext], Any]


class TaskHandle:
    def __init__(self, store: TaskStore, task_id: str):
        self.store = store
        self.id = task_id

    @property
    def status(self) -> TaskStatus:
        return self.store.get(self.id).status

    def snapshot(self) -> TaskRecord:
        return self.store.get(self.id)

    def cancel(self) -> bool:
        return self.store.cancel(self.id)

    def result(self, timeout: float | None = None, *, poll_interval: float = 0.05) -> Any:
        deadline = None if timeout is None else time.time() + timeout
        while True:
            row = self.store.get(self.id)
            if row.status == TaskStatus.COMPLETED:
                return row.result
            if row.status == TaskStatus.FAILED:
                raise RuntimeError(row.error or f"task {self.id} failed")
            if row.status == TaskStatus.CANCELLED:
                raise TaskCancelled(self.id)
            if deadline is not None and time.time() >= deadline:
                raise TimeoutError(self.id)
            time.sleep(poll_interval)


class TaskScheduler:
    """Small persistent worker pool.

    Register handlers before start(). On restart, call start(recover_interrupted=True)
    after registering the same kinds and unfinished tasks will be resumed.
    """

    def __init__(self, store: TaskStore, *, max_workers: int = 4, poll_interval: float = 0.05):
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        self.store = store
        self.max_workers = int(max_workers)
        self.poll_interval = float(poll_interval)
        self.handlers: dict[str, TaskHandler] = {}
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []

    @classmethod
    def for_project(cls, project: Any, *, max_workers: int = 4) -> "TaskScheduler":
        state_dir = Path(project.memory.path).parent
        return cls(TaskStore(state_dir / "tasks.sqlite3"), max_workers=max_workers)

    def register(self, kind: str, handler: TaskHandler, *, replace: bool = False) -> None:
        if kind in self.handlers and not replace:
            raise KeyError(f"handler already registered for task kind={kind}")
        self.handlers[kind] = handler
        self._wake.set()

    def submit(
        self,
        kind: str,
        *,
        project_id: str,
        session_id: str | None,
        payload: dict[str, Any] | None = None,
        max_retries: int = 0,
        timeout_seconds: float | None = None,
    ) -> TaskHandle:
        record = self.store.create(
            project_id=project_id,
            session_id=session_id,
            kind=kind,
            payload=payload,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )
        self._wake.set()
        return TaskHandle(self.store, record.id)

    def start(self, *, recover_interrupted: bool = True) -> "TaskScheduler":
        if self._threads:
            return self
        if recover_interrupted:
            self.store.recover_interrupted()
        self._stop.clear()
        for i in range(self.max_workers):
            t = threading.Thread(target=self._worker, name=f"agentcore-task-{i}", daemon=True)
            t.start()
            self._threads.append(t)
        return self

    def shutdown(self, *, wait: bool = True) -> None:
        self._stop.set()
        self._wake.set()
        if wait:
            for thread in self._threads:
                thread.join(timeout=5)
        self._threads.clear()

    def __enter__(self) -> "TaskScheduler":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.shutdown(wait=True)

    def _worker(self) -> None:
        while not self._stop.is_set():
            record = self.store.claim_next(kinds=set(self.handlers))
            if record is None:
                self._wake.wait(self.poll_interval)
                self._wake.clear()
                continue
            handler = self.handlers.get(record.kind)
            if handler is None:
                # Another worker/process can register the handler later.
                self.store.fail(record.id, f"no handler registered for kind={record.kind}")
                continue
            ctx = TaskContext(self.store, record)
            try:
                ctx.checkpoint()
                result = handler(record.payload, ctx)
                ctx.checkpoint()
                current = self.store.get(record.id)
                if current.status != TaskStatus.CANCELLED:
                    self.store.complete(record.id, result)
            except TaskCancelled:
                self.store.cancel(record.id)
            except Exception as exc:  # worker boundary: persist full failure context
                detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
                self.store.fail(record.id, detail)
                self._wake.set()
