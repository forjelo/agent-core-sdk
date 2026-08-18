"""Wiring example only. Requires provider API keys already stored in AgentVault."""
from agentcore import (
    AgentKernel,
    ProjectContext,
    LLMRouter,
    ModelRoute,
    RoutePolicy,
    OpenAICompatibleAdapter,
    GeminiAdapter,
    AnthropicAdapter,
)

# See README for full vault-backed provider wiring.
project = ProjectContext.open(".")
print("project", project.project_id, "session", project.session.id)
print("Create a vault and wire providers as shown in README.md")
