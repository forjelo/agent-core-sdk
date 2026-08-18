"""Minimal local calibration lifecycle without an MCP client."""
from agentcore import AgentControlPlane

control = AgentControlPlane(".")
print(control.inspect_rag())

proposal = control.propose(
    title="Reduce noisy retrieval",
    rationale="Use fewer vector hits before adding more context.",
    changes=[
        {"action": "project.config.set", "key": "rag.top_k", "value": 6},
    ],
)

print(control.evaluate(proposal.id))
print(f"Approve locally with: agentcore calibrate approve {proposal.id}")
