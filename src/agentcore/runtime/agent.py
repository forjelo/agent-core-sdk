from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from agentcore.context.project import ProjectContext
from .subagents import SpawnPolicy, SubAgentBudget, SubAgentManager
from .tasks import TaskHandle, TaskScheduler


class ModelAdapter(Protocol):
    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, str]],
        context: dict[str, Any],
    ) -> str: ...


@dataclass
class AgentKernel:
    """Domain-agnostic kernel.

    Specialist behavior remains outside the SDK. The kernel owns durable project/session
    context and exposes generic orchestration primitives such as background execution and
    child sessions.
    """

    project: ProjectContext
    model: ModelAdapter
    system_prompt: str
    rag: Any | None = None
    skills: list[Any] = field(default_factory=list)
    mcp: Any | None = None
    agent_name: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    depth: int = 0
    spawn_policy: SpawnPolicy = field(default_factory=SpawnPolicy)
    rag_top_k: int = 8
    rag_graph_depth: int = 1
    memory_recent_limit: int = 30
    memory_context_limit: int = 100

    def build_context(self, user_input: str) -> dict[str, Any]:
        persistent = self.project.memory.context(
            self.project.project_id, self.project.session.id, self.memory_context_limit
        )
        recent = self.project.memory.recent(
            self.project.project_id, self.project.session.id, self.memory_recent_limit
        )
        retrieved = (
            []
            if self.rag is None
            else [h.__dict__ for h in self.rag.search(
                user_input, k=self.rag_top_k, graph_depth=self.rag_graph_depth
            )]
        )
        return {
            "project_id": self.project.project_id,
            "session_id": self.project.session.id,
            "agent_depth": self.depth,
            "agent": {"name": self.agent_name, "config": dict(self.config)},
            "injected_context": persistent,
            "recent_memory": list(reversed(recent)),
            "retrieved": retrieved,
            "skills": [getattr(s, "__dict__", s) for s in self.skills],
            "mcp_servers": (
                [] if self.mcp is None else [s.__dict__ for s in self.mcp.all()]
            ),
        }

    def run(self, user_input: str) -> str:
        self.project.memory.append(
            self.project.project_id,
            self.project.session.id,
            "user",
            user_input,
        )
        ctx = self.build_context(user_input)
        output = self.model.complete(
            system=self.system_prompt,
            messages=[{"role": "user", "content": user_input}],
            context=ctx,
        )
        self.project.memory.append(
            self.project.project_id,
            self.project.session.id,
            "assistant",
            output,
        )
        return output

    @property
    def subagents(self) -> SubAgentManager:
        return SubAgentManager(self)

    def spawn(
        self,
        *,
        role: str,
        objective: str,
        route: Any | None = None,
        system_prompt: str | None = None,
        budget: SubAgentBudget | None = None,
    ) -> "AgentKernel":
        return self.subagents.spawn(
            role=role,
            objective=objective,
            route=route,
            system_prompt=system_prompt,
            budget=budget,
        )

    def task_scheduler(self, *, max_workers: int | None = None) -> TaskScheduler:
        """Create a project-scoped persistent task scheduler.

        A per-agent default of spawn_policy.max_concurrency prevents accidental unbounded
        fan-out. Applications may explicitly choose a smaller/larger worker count.
        """
        return TaskScheduler.for_project(
            self.project,
            max_workers=max_workers or self.spawn_policy.max_concurrency,
        )

    def bind_background(self, scheduler: TaskScheduler) -> str:
        """Bind this agent session to a durable task kind.

        Call this again after process restart before scheduler.start(); queued tasks for
        this agent session can then resume from SQLite.
        """
        kind = f"agentcore.agent:{self.project.project_id}:{self.project.session.id}"

        def run_agent(payload: dict[str, Any], task_ctx: Any) -> Any:
            task_ctx.checkpoint()
            return self.run(str(payload["input"]))

        if kind not in scheduler.handlers:
            scheduler.register(kind, run_agent)
        return kind

    def run_background(
        self,
        user_input: str,
        *,
        scheduler: TaskScheduler,
        max_retries: int = 0,
        timeout_seconds: float | None = None,
    ) -> TaskHandle:
        kind = self.bind_background(scheduler)
        return scheduler.submit(
            kind,
            project_id=self.project.project_id,
            session_id=self.project.session.id,
            payload={"input": user_input},
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )

    def spawn_background(
        self,
        *,
        scheduler: TaskScheduler,
        role: str,
        objective: str,
        route: Any | None = None,
        system_prompt: str | None = None,
        budget: SubAgentBudget | None = None,
        max_retries: int = 0,
        timeout_seconds: float | None = None,
    ) -> TaskHandle:
        return self.subagents.spawn_background(
            scheduler=scheduler,
            role=role,
            objective=objective,
            route=route,
            system_prompt=system_prompt,
            budget=budget,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )
