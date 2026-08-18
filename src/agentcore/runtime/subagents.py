from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .agent import AgentKernel
    from .tasks import TaskContext, TaskHandle, TaskScheduler


class SpawnLimitExceeded(RuntimeError):
    pass


class AgentBudgetExceeded(RuntimeError):
    pass


@dataclass(frozen=True)
class SpawnPolicy:
    max_depth: int = 2
    max_children: int = 8
    max_concurrency: int = 4


@dataclass(frozen=True)
class SubAgentBudget:
    max_requests: int | None = 20
    max_tokens: int | None = 80_000
    max_usd: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "max_requests": self.max_requests,
            "max_tokens": self.max_tokens,
            "max_usd": self.max_usd,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> "SubAgentBudget":
        value = value or {}
        return cls(
            max_requests=value.get("max_requests", 20),
            max_tokens=value.get("max_tokens", 80_000),
            max_usd=value.get("max_usd"),
        )


class BudgetedModelAdapter:
    """Per-session request/token guard around any ModelAdapter.

    Token counts are conservative estimates when the wrapped adapter does not expose
    token usage. USD enforcement is intentionally unavailable without an explicit cost
    estimator; the core will never silently invent provider pricing.
    """

    def __init__(
        self,
        model: Any,
        *,
        memory: Any,
        project_id: str,
        session_id: str,
        budget: SubAgentBudget,
        cost_estimator: Any | None = None,
    ):
        self.model = model
        self.memory = memory
        self.project_id = project_id
        self.session_id = session_id
        self.budget = budget
        self.cost_estimator = cost_estimator

    @staticmethod
    def _estimate_tokens(value: Any) -> int:
        text = (
            value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False, default=str)
        )
        # Guardrail estimate, not billing: roughly 4 chars/token.
        return max(1, (len(text) + 3) // 4)

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        context: dict[str, Any],
    ) -> str:
        usage = self.memory.agent_usage(self.project_id, self.session_id)
        input_tokens = (
            self._estimate_tokens(system)
            + self._estimate_tokens(messages)
            + self._estimate_tokens(context)
        )
        if (
            self.budget.max_requests is not None
            and usage["requests"] >= self.budget.max_requests
        ):
            raise AgentBudgetExceeded(
                f"sub-agent request budget exhausted: {usage['requests']}/{self.budget.max_requests}"
            )
        if (
            self.budget.max_tokens is not None
            and usage["tokens"] + input_tokens > self.budget.max_tokens
        ):
            raise AgentBudgetExceeded(
                f"sub-agent token budget would be exceeded: "
                f"{usage['tokens']}+{input_tokens}/{self.budget.max_tokens}"
            )
        if self.budget.max_usd is not None and self.cost_estimator is None:
            raise AgentBudgetExceeded(
                "max_usd requires a provider/application cost_estimator; SDK will not invent prices"
            )

        output = self.model.complete(
            system=system, messages=messages, context=context
        )
        output_tokens = self._estimate_tokens(output)
        cost = 0.0
        if self.cost_estimator is not None:
            cost = float(
                self.cost_estimator(
                    input_tokens=input_tokens, output_tokens=output_tokens
                )
            )
            if (
                self.budget.max_usd is not None
                and usage["usd"] + cost > self.budget.max_usd
            ):
                raise AgentBudgetExceeded(
                    f"sub-agent USD budget would be exceeded: "
                    f"{usage['usd'] + cost:.6f}/{self.budget.max_usd:.6f}"
                )
        self.memory.add_agent_usage(
            self.project_id,
            self.session_id,
            requests=1,
            tokens=input_tokens + output_tokens,
            usd=cost,
        )
        return output


class SubAgentManager:
    def __init__(self, parent: "AgentKernel"):
        self.parent = parent

    def _base_model(self) -> Any:
        # Do not make a grandchild consume its parent's budget ledger.
        model = self.parent.model
        if isinstance(model, BudgetedModelAdapter):
            return model.model
        return model

    def _resolve_model(
        self,
        *,
        child_project: Any,
        route: Any | None,
        budget: SubAgentBudget,
    ) -> Any:
        child_model = self._base_model()
        if route is not None:
            binder = getattr(child_model, "bind_route", None)
            if binder is None:
                # RoutedModelAdapter exposes its router, allowing route rebinding.
                router = getattr(child_model, "router", None)
                binder = None if router is None else getattr(router, "bind_route", None)
            if binder is None:
                raise TypeError(
                    "route requested but model adapter does not support bind_route()"
                )
            child_model = binder(route)
        return BudgetedModelAdapter(
            child_model,
            memory=child_project.memory,
            project_id=child_project.project_id,
            session_id=child_project.session.id,
            budget=budget,
        )

    def spawn(
        self,
        *,
        role: str,
        objective: str,
        route: Any | None = None,
        system_prompt: str | None = None,
        budget: SubAgentBudget | None = None,
    ) -> "AgentKernel":
        from .agent import AgentKernel

        policy = self.parent.spawn_policy
        if self.parent.depth >= policy.max_depth:
            raise SpawnLimitExceeded(
                f"max sub-agent depth reached: depth={self.parent.depth}, "
                f"max_depth={policy.max_depth}"
            )
        children = self.parent.project.memory.count_agent_children(
            self.parent.project.project_id, self.parent.project.session.id
        )
        if children >= policy.max_children:
            raise SpawnLimitExceeded(
                f"max children reached for session {self.parent.project.session.id}: "
                f"{children}/{policy.max_children}"
            )

        child_project = self.parent.project.new_child_session()
        selected_budget = budget or SubAgentBudget()
        child_model = self._resolve_model(
            child_project=child_project, route=route, budget=selected_budget
        )

        self.parent.project.memory.register_agent_relation(
            project_id=self.parent.project.project_id,
            parent_session_id=self.parent.project.session.id,
            child_session_id=child_project.session.id,
            role=role,
            objective=objective,
            route=None if route is None else str(getattr(route, "value", route)),
            budget=selected_budget.as_dict(),
            depth=self.parent.depth + 1,
        )

        return AgentKernel(
            project=child_project,
            model=child_model,
            system_prompt=system_prompt or self.parent.system_prompt,
            rag=self.parent.rag,
            skills=list(self.parent.skills),
            mcp=self.parent.mcp,
            agent_name=self.parent.agent_name,
            config=dict(self.parent.config),
            depth=self.parent.depth + 1,
            spawn_policy=self.parent.spawn_policy,
        )

    def _task_kind(self) -> str:
        return (
            f"agentcore.subagent:{self.parent.project.project_id}:"
            f"{self.parent.project.session.id}"
        )

    def bind_background(self, scheduler: "TaskScheduler") -> str:
        """Bind durable sub-agent tasks for this parent session.

        Re-run this after process restart. The handler reconstructs the child from its
        persisted session id and payload instead of relying on an in-memory closure.
        """
        from .agent import AgentKernel

        kind = self._task_kind()

        def run_child(payload: dict[str, Any], task_ctx: "TaskContext") -> Any:
            task_ctx.checkpoint()
            child_project = self.parent.project.with_session(payload["child_session_id"])
            route = payload.get("route")
            selected_budget = SubAgentBudget.from_dict(payload.get("budget"))
            child_model = self._resolve_model(
                child_project=child_project, route=route, budget=selected_budget
            )
            child = AgentKernel(
                project=child_project,
                model=child_model,
                system_prompt=payload.get("system_prompt") or self.parent.system_prompt,
                rag=self.parent.rag,
                skills=list(self.parent.skills),
                mcp=self.parent.mcp,
                agent_name=self.parent.agent_name,
                config=dict(self.parent.config),
                depth=int(payload.get("depth", self.parent.depth + 1)),
                spawn_policy=self.parent.spawn_policy,
            )
            return child.run(str(payload["objective"]))

        if kind not in scheduler.handlers:
            scheduler.register(kind, run_child)
        return kind

    def spawn_background(
        self,
        *,
        scheduler: "TaskScheduler",
        role: str,
        objective: str,
        route: Any | None = None,
        system_prompt: str | None = None,
        budget: SubAgentBudget | None = None,
        max_retries: int = 0,
        timeout_seconds: float | None = None,
    ) -> "TaskHandle":
        selected_budget = budget or SubAgentBudget()
        child = self.spawn(
            role=role,
            objective=objective,
            route=route,
            system_prompt=system_prompt,
            budget=selected_budget,
        )
        kind = self.bind_background(scheduler)
        route_value = None if route is None else str(getattr(route, "value", route))
        return scheduler.submit(
            kind,
            project_id=child.project.project_id,
            session_id=child.project.session.id,
            payload={
                "child_session_id": child.project.session.id,
                "objective": objective,
                "role": role,
                "route": route_value,
                "budget": selected_budget.as_dict(),
                "system_prompt": system_prompt,
                "depth": child.depth,
            },
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )
