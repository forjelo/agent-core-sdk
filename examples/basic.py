from pathlib import Path
from agentcore import ProjectContext, AgentKernel

class EchoModel:
    def complete(self, *, system, messages, context):
        return f"session={context['session_id']} input={messages[-1]['content']}"

project=ProjectContext.open(Path.cwd(), state_dir=".agentcore")
project.inject("architecture", "This project uses a domain-specific agent built on Agent Core SDK.", priority=100)
agent=AgentKernel(project=project, model=EchoModel(), system_prompt="You are a domain specialist supplied by the application.")
print(agent.run("hello"))
