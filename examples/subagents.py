from agentcore import AgentKernel, ProjectContext, SubAgentBudget


class Echo:
    def complete(self, *, system, messages, context):
        return f"depth={context['agent_depth']} session={context['session_id']}"


project = ProjectContext.open(".")
agent = AgentKernel(project=project, model=Echo(), system_prompt="Example agent")

child = agent.spawn(
    role="worker",
    objective="do isolated work",
    budget=SubAgentBudget(max_requests=3, max_tokens=10_000),
)
print(child.run("go"))
