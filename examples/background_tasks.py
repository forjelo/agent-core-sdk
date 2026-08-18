from agentcore import AgentKernel, ProjectContext


class Echo:
    def complete(self, *, system, messages, context):
        return f"[{context['session_id']}] {messages[-1]['content']}"


project = ProjectContext.open(".")
agent = AgentKernel(project=project, model=Echo(), system_prompt="Example agent")
scheduler = agent.task_scheduler(max_workers=2)

with scheduler:
    task = agent.run_background("hello from background", scheduler=scheduler)
    print(task.id)
    print(task.result())
