---
sidebar_position: 2
---
# Background tasks

`TaskScheduler` is a lightweight persistent worker pool backed by SQLite WAL.

```python
scheduler = agent.task_scheduler(max_workers=4)

with scheduler:
    handle = agent.run_background(
        "Do the long-running work",
        scheduler=scheduler,
        max_retries=2,
    )
    print(handle.id)
    print(handle.result())
```

## Generic handlers

Applications can register any JSON-addressable task kind:

```python
from agentcore import TaskScheduler, TaskStore

scheduler = TaskScheduler(TaskStore(".agentcore/tasks.sqlite3"), max_workers=2)

scheduler.register(
    "project.index",
    lambda payload, ctx: index_project(payload["root"]),
)

scheduler.start()
handle = scheduler.submit(
    "project.index",
    project_id=project.project_id,
    session_id=project.session.id,
    payload={"root": str(project.root)},
)
```

## Restart recovery

Handlers are code and are not serialized. Tasks persist their `kind`, payload, status, attempts, retry policy, and result. After a process restart:

1. construct the same `TaskStore`;
2. register the handlers again;
3. call `scheduler.start(recover_interrupted=True)`.

Tasks left `running` by an interrupted process are returned to `queued`.

Timeouts and cancellations are cooperative. Long handlers should call `TaskContext.checkpoint()` at safe boundaries.
