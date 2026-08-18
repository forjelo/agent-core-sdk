---
sidebar_position: 3
---
# Sub-agents

A sub-agent is a real child session, not another prompt stuffed into the parent conversation.

```python
from agentcore import SubAgentBudget

child = agent.spawn(
    role="researcher",
    objective="Investigate the dependency",
    route="research",
    budget=SubAgentBudget(
        max_requests=12,
        max_tokens=40_000,
    ),
)

result = child.run("Investigate the dependency")
```

The parent and child share project-level memory/RAG infrastructure but have independent conversational memory and usage ledgers.

## Fan-out guardrails

```python
from agentcore import AgentKernel, SpawnPolicy

agent = AgentKernel(
    ...,
    spawn_policy=SpawnPolicy(
        max_depth=2,
        max_children=8,
        max_concurrency=4,
    ),
)
```

These limits prevent uncontrolled recursive spawning. `agent.task_scheduler()` also defaults its worker count to `max_concurrency`.

## Background sub-agents

```python
scheduler = agent.task_scheduler()
handle = agent.spawn_background(
    scheduler=scheduler,
    role="researcher",
    route="research",
    objective="Research the current state of X",
)

with scheduler:
    result = handle.result()
```

The child session ID is stored with the task. After restart, call `agent.subagents.bind_background(scheduler)` before starting the scheduler to rebind persisted child tasks.
