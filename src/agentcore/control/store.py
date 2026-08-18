from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
import sqlite3
import time
import uuid
from typing import Any


class ProposalStatus(str, Enum):
    PROPOSED = "proposed"
    EVALUATED = "evaluated"
    APPROVED = "approved"
    COMMITTED = "committed"
    REJECTED = "rejected"
    ROLLED_BACK = "rolled_back"


@dataclass(frozen=True)
class CalibrationProposal:
    id: str
    project_id: str
    agent_name: str
    title: str
    rationale: str
    changes: list[dict[str, Any]]
    status: ProposalStatus
    created_at: float
    evaluation: dict[str, Any] | None = None
    approved_by: str | None = None
    commit_id: str | None = None


class CalibrationStore:
    """Persistent calibration ledger.

    The database contains proposals, evaluation reports, approvals and reversible commit
    snapshots. It deliberately contains no credential plaintext and no Vault decryption API.
    """

    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._migrate()

    def _migrate(self) -> None:
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS calibration_proposals(
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL,
              agent_name TEXT NOT NULL,
              title TEXT NOT NULL,
              rationale TEXT NOT NULL,
              changes_json TEXT NOT NULL,
              status TEXT NOT NULL,
              evaluation_json TEXT,
              approved_by TEXT,
              commit_id TEXT,
              created_at REAL NOT NULL,
              evaluated_at REAL,
              approved_at REAL,
              committed_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_calibration_project_agent
              ON calibration_proposals(project_id, agent_name, created_at DESC);
            CREATE TABLE IF NOT EXISTS calibration_commits(
              id TEXT PRIMARY KEY,
              proposal_id TEXT NOT NULL,
              project_id TEXT NOT NULL,
              agent_name TEXT NOT NULL,
              before_json TEXT NOT NULL,
              after_json TEXT NOT NULL,
              created_at REAL NOT NULL,
              rolled_back_at REAL
            );
            """
        )
        self._db.commit()

    @staticmethod
    def _proposal(row: sqlite3.Row) -> CalibrationProposal:
        return CalibrationProposal(
            id=row["id"],
            project_id=row["project_id"],
            agent_name=row["agent_name"],
            title=row["title"],
            rationale=row["rationale"],
            changes=list(json.loads(row["changes_json"])),
            status=ProposalStatus(row["status"]),
            created_at=float(row["created_at"]),
            evaluation=None if not row["evaluation_json"] else dict(json.loads(row["evaluation_json"])),
            approved_by=row["approved_by"],
            commit_id=row["commit_id"],
        )

    def create(self, *, project_id: str, agent_name: str, title: str, rationale: str, changes: list[dict[str, Any]]) -> CalibrationProposal:
        proposal_id = "cal_" + uuid.uuid4().hex[:16]
        now = time.time()
        self._db.execute(
            """INSERT INTO calibration_proposals(
              id,project_id,agent_name,title,rationale,changes_json,status,created_at
            ) VALUES(?,?,?,?,?,?,?,?)""",
            (proposal_id, project_id, agent_name, title, rationale, json.dumps(changes, ensure_ascii=False), ProposalStatus.PROPOSED.value, now),
        )
        self._db.commit()
        return self.get(proposal_id)

    def get(self, proposal_id: str) -> CalibrationProposal:
        row = self._db.execute("SELECT * FROM calibration_proposals WHERE id=?", (proposal_id,)).fetchone()
        if row is None:
            raise KeyError(proposal_id)
        return self._proposal(row)

    def list(self, *, project_id: str, agent_name: str | None = None, limit: int = 50) -> list[CalibrationProposal]:
        sql = "SELECT * FROM calibration_proposals WHERE project_id=?"
        args: list[Any] = [project_id]
        if agent_name:
            sql += " AND agent_name=?"
            args.append(agent_name)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))
        return [self._proposal(row) for row in self._db.execute(sql, args)]

    def set_evaluation(self, proposal_id: str, report: dict[str, Any]) -> CalibrationProposal:
        current = self.get(proposal_id)
        if current.status not in {ProposalStatus.PROPOSED, ProposalStatus.EVALUATED}:
            raise ValueError(f"cannot evaluate proposal in status {current.status.value}")
        self._db.execute(
            "UPDATE calibration_proposals SET status=?, evaluation_json=?, evaluated_at=? WHERE id=?",
            (ProposalStatus.EVALUATED.value, json.dumps(report, ensure_ascii=False), time.time(), proposal_id),
        )
        self._db.commit()
        return self.get(proposal_id)

    def approve(self, proposal_id: str, approved_by: str) -> CalibrationProposal:
        current = self.get(proposal_id)
        if current.status != ProposalStatus.EVALUATED:
            raise ValueError("proposal must be evaluated before approval")
        self._db.execute(
            "UPDATE calibration_proposals SET status=?, approved_by=?, approved_at=? WHERE id=?",
            (ProposalStatus.APPROVED.value, approved_by, time.time(), proposal_id),
        )
        self._db.commit()
        return self.get(proposal_id)

    def reject(self, proposal_id: str) -> CalibrationProposal:
        current = self.get(proposal_id)
        if current.status in {ProposalStatus.COMMITTED, ProposalStatus.ROLLED_BACK}:
            raise ValueError("committed proposal cannot be rejected")
        self._db.execute("UPDATE calibration_proposals SET status=? WHERE id=?", (ProposalStatus.REJECTED.value, proposal_id))
        self._db.commit()
        return self.get(proposal_id)

    def record_commit(self, proposal_id: str, *, project_id: str, agent_name: str, before: dict[str, Any], after: dict[str, Any]) -> str:
        current = self.get(proposal_id)
        if current.status != ProposalStatus.APPROVED:
            raise ValueError("proposal must be locally approved before commit")
        commit_id = "cc_" + uuid.uuid4().hex[:16]
        now = time.time()
        self._db.execute(
            "INSERT INTO calibration_commits(id,proposal_id,project_id,agent_name,before_json,after_json,created_at) VALUES(?,?,?,?,?,?,?)",
            (commit_id, proposal_id, project_id, agent_name, json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False), now),
        )
        self._db.execute(
            "UPDATE calibration_proposals SET status=?, commit_id=?, committed_at=? WHERE id=?",
            (ProposalStatus.COMMITTED.value, commit_id, now, proposal_id),
        )
        self._db.commit()
        return commit_id

    def get_commit(self, commit_id: str) -> dict[str, Any]:
        row = self._db.execute("SELECT * FROM calibration_commits WHERE id=?", (commit_id,)).fetchone()
        if row is None:
            raise KeyError(commit_id)
        return {
            "id": row["id"],
            "proposal_id": row["proposal_id"],
            "project_id": row["project_id"],
            "agent_name": row["agent_name"],
            "before": json.loads(row["before_json"]),
            "after": json.loads(row["after_json"]),
            "created_at": float(row["created_at"]),
            "rolled_back_at": row["rolled_back_at"],
        }

    def mark_rolled_back(self, commit_id: str) -> None:
        commit = self.get_commit(commit_id)
        now = time.time()
        self._db.execute("UPDATE calibration_commits SET rolled_back_at=? WHERE id=?", (now, commit_id))
        self._db.execute(
            "UPDATE calibration_proposals SET status=? WHERE id=?",
            (ProposalStatus.ROLLED_BACK.value, commit["proposal_id"]),
        )
        self._db.commit()
