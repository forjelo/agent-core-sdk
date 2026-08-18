from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .contracts import ModelRoute, RoutePolicy


class RouteBudgetExceeded(RuntimeError):
    pass


class UsageLedger:
    """Persistent request ledger for local RPM/RPD guards across process restarts."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS llm_calls(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              day TEXT NOT NULL,
              route TEXT NOT NULL,
              provider TEXT NOT NULL,
              model TEXT NOT NULL,
              created_at TEXT NOT NULL
            )
            """
        )
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_llm_calls_day_route ON llm_calls(day, route)"
        )
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_llm_calls_created_route ON llm_calls(created_at, route)"
        )
        self._db.commit()

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _day_for(policy: RoutePolicy, now: datetime) -> str:
        try:
            zone = ZoneInfo(policy.daily_reset_timezone)
        except Exception as exc:
            raise ValueError(f"invalid daily_reset_timezone: {policy.daily_reset_timezone}") from exc
        return now.astimezone(zone).date().isoformat()

    def count_day(self, route: ModelRoute, day: str) -> int:
        row = self._db.execute(
            "SELECT COUNT(*) FROM llm_calls WHERE day=? AND route=?",
            (day, route.value),
        ).fetchone()
        return int(row[0])

    def count_last_minute(self, route: ModelRoute, *, now: datetime | None = None) -> int:
        now = now or self._now()
        cutoff = (now - timedelta(minutes=1)).isoformat()
        row = self._db.execute(
            "SELECT COUNT(*) FROM llm_calls WHERE route=? AND created_at>=?",
            (route.value, cutoff),
        ).fetchone()
        return int(row[0])

    def count_today(self, route: ModelRoute, *, timezone_name: str = "UTC") -> int:
        policy = RoutePolicy(daily_reset_timezone=timezone_name)
        return self.count_day(route, self._day_for(policy, self._now()))

    def reserve(self, route: ModelRoute, provider: str, model: str, policy: RoutePolicy):
        with self._lock:
            now = self._now()
            if policy.max_calls_per_minute is not None:
                minute_used = self.count_last_minute(route, now=now)
                if minute_used >= policy.max_calls_per_minute:
                    raise RouteBudgetExceeded(
                        f"per-minute call budget exhausted for route={route.value}: "
                        f"{minute_used}/{policy.max_calls_per_minute}"
                    )

            day = self._day_for(policy, now)
            day_used = self.count_day(route, day)
            if policy.max_calls_per_day is not None and day_used >= policy.max_calls_per_day:
                raise RouteBudgetExceeded(
                    f"daily call budget exhausted for route={route.value}: "
                    f"{day_used}/{policy.max_calls_per_day}"
                )

            self._db.execute(
                "INSERT INTO llm_calls(day,route,provider,model,created_at) VALUES(?,?,?,?,?)",
                (day, route.value, provider, model, now.isoformat()),
            )
            self._db.commit()
