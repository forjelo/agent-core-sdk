from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class ModelRoute(str, Enum):
    """Semantic routes. The router chooses by responsibility, not by model ranking."""

    SUMMARIZE = "summarize"
    RESEARCH = "research"
    RUNTIME = "runtime"
    ARCHITECTURE = "architecture"


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    route: ModelRoute
    usage: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RoutePolicy:
    """Local quota/budget guardrail.

    Provider limits change by account/project/tier. Mirror the active limits from the
    provider console here instead of hardcoding undocumented quotas in the SDK.
    """

    max_calls_per_minute: int | None = None
    max_calls_per_day: int | None = None
    max_output_tokens: int | None = None
    daily_reset_timezone: str = "UTC"

    @classmethod
    def from_env(
        cls,
        prefix: str,
        *,
        max_output_tokens: int | None = None,
        daily_reset_timezone: str = "UTC",
    ) -> "RoutePolicy":
        def env_int(name: str) -> int | None:
            value = os.getenv(name)
            return None if value in (None, "") else int(value)

        prefix = prefix.upper().rstrip("_")
        return cls(
            max_calls_per_minute=env_int(f"{prefix}_RPM"),
            max_calls_per_day=env_int(f"{prefix}_RPD"),
            max_output_tokens=max_output_tokens,
            daily_reset_timezone=daily_reset_timezone,
        )


class ProviderAdapter(Protocol):
    name: str
    model: str

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        max_output_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> LLMResponse: ...


class RetrievalPlugin(Protocol):
    """Domain-neutral retrieval hook. A specialist may implement this with SearXNG, etc."""

    def retrieve(self, query: str, *, limit: int = 8) -> list[dict[str, Any]]: ...
