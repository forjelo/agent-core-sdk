from __future__ import annotations

from pathlib import Path
from typing import Any

from .service import AgentControlPlane
from agentcore.agents import AgentProfile, clone_agent, create_agent, delete_agent, list_agents, rename_agent


def build_control_mcp(root: str | Path = ".", *, agent_name: str | None = None, allow_client_writes: bool = False):
    """Build the AgentCore Control MCP server.

    Default mode is observe/propose/evaluate. Approval, commit and rollback are intentionally
    absent unless ``allow_client_writes`` is explicitly enabled; local CLI approval is the
    safer default.
    """
    try:
        # MCP Python SDK v2 public API.
        from mcp.server import MCPServer
    except ImportError:  # compatibility with v1/internal layouts
        try:
            from mcp.server.mcpserver import MCPServer
        except ImportError:
            try:
                from mcp.server.fastmcp import FastMCP as MCPServer
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError('MCP support missing; install Agent Core with the "mcp" extra') from exc

    control = AgentControlPlane(root, agent_name=agent_name)

    def plane(name: str = "") -> AgentControlPlane:
        return control if not name else AgentControlPlane(control.root, agent_name=name)
    instructions = (
        "Inspect and calibrate an Agent Core agent. Never request credential plaintext. "
        "Use inspect -> propose -> evaluate. Human approval is required before commit."
    )
    try:
        mcp = MCPServer("AgentCore Control", instructions=instructions)
    except TypeError:  # older MCP Python SDK compatibility
        mcp = MCPServer("AgentCore Control")

    @mcp.tool()
    def agent_inspect(memory_samples: int = 0, agent_name: str = "") -> dict[str, Any]:
        """Inspect one named agent (or the current default). Samples are redacted."""
        return plane(agent_name).inspect(memory_samples=max(0, min(int(memory_samples), 20)))

    @mcp.tool()
    def agent_rag_inspect(agent_name: str = "") -> dict[str, Any]:
        """Inspect RAG/vector/graph statistics and active retrieval policy."""
        return plane(agent_name).inspect_rag()

    @mcp.tool()
    def agent_memory_inspect(samples: int = 0, agent_name: str = "") -> dict[str, Any]:
        """Inspect memory statistics; optional samples are aggressively redacted."""
        return plane(agent_name).inspect_memory(samples=max(0, min(int(samples), 20)))

    @mcp.tool()
    def agent_prompt_inspect(agent_name: str = "") -> dict[str, Any]:
        """Inspect a named agent's active versioned AGENT.md after secret redaction."""
        return plane(agent_name).inspect_prompt()

    @mcp.tool()
    def agent_calibration_propose(title: str, rationale: str, changes: list[dict[str, Any]], agent_name: str = "") -> dict[str, Any]:
        """Create a durable calibration proposal for a named agent. This does not modify the agent."""
        p = plane(agent_name).propose(title=title, rationale=rationale, changes=changes)
        return {"proposal_id": p.id, "status": p.status.value, "next": "evaluate"}

    @mcp.tool()
    def agent_calibration_evaluate(proposal_id: str, agent_name: str = "") -> dict[str, Any]:
        """Dry-run/validate a proposal and return risk plus diffs. Human approval is still required."""
        return plane(agent_name).evaluate(proposal_id)

    @mcp.tool()
    def agent_calibration_status(proposal_id: str, agent_name: str = "") -> dict[str, Any]:
        """Read one proposal and its evaluation/approval/commit status."""
        return plane(agent_name).proposal(proposal_id)

    @mcp.tool()
    def agent_calibration_list(limit: int = 20, agent_name: str = "") -> list[dict[str, Any]]:
        """List recent calibration proposals for a named agent."""
        return plane(agent_name).proposals(limit=max(1, min(int(limit), 100)))

    @mcp.tool()
    def agent_list() -> list[dict[str, Any]]:
        """List named agents in this project. Safe read-only operation."""
        items = []
        for name in list_agents(control.root):
            profile = AgentProfile.load(control.root, name)
            items.append({
                "name": name,
                "display_name": profile.display_name,
                "prompt_version": profile.prompt_version,
                "skills": list(profile.skills),
                "mcps": list(profile.mcps),
            })
        return items

    if allow_client_writes:
        @mcp.tool()
        def agent_create(name: str, display_name: str = "", system_prompt: str = "") -> dict[str, Any]:
            """Create a named agent after the host/user explicitly confirms this write tool call."""
            profile = create_agent(
                control.root, name,
                display_name=(display_name or None),
                system_prompt_text=(system_prompt or None),
            )
            return {"created": profile.name, "display_name": profile.display_name}

        @mcp.tool()
        def agent_clone(source: str, target: str, display_name: str = "") -> dict[str, Any]:
            """Clone an existing agent profile, prompt and local skills."""
            profile = clone_agent(control.root, source, target, display_name=(display_name or None))
            return {"created": profile.name, "cloned_from": source}

        @mcp.tool()
        def agent_rename(old: str, new: str) -> dict[str, Any]:
            """Rename an existing named agent."""
            profile = rename_agent(control.root, old, new)
            return {"renamed": old, "name": profile.name}

        @mcp.tool()
        def agent_delete(name: str) -> dict[str, Any]:
            """Delete a named agent. The last remaining project agent cannot be deleted."""
            delete_agent(control.root, name)
            return {"deleted": name}

        @mcp.tool()
        def agent_calibration_approve(proposal_id: str, approved_by: str = "mcp-client-confirmed-user", agent_name: str = "") -> dict[str, Any]:
            """Approve an evaluated proposal. Expose only when the MCP host guarantees user confirmation."""
            p = plane(agent_name).approve(proposal_id, approved_by=approved_by)
            return {"proposal_id": p.id, "status": p.status.value, "approved_by": p.approved_by}

        @mcp.tool()
        def agent_calibration_commit(proposal_id: str, agent_name: str = "") -> dict[str, Any]:
            """Commit an already-approved calibration proposal and record a reversible snapshot."""
            return plane(agent_name).commit(proposal_id)

        @mcp.tool()
        def agent_calibration_rollback(commit_id: str, approved_by: str = "mcp-client-confirmed-user", agent_name: str = "") -> dict[str, Any]:
            """Rollback a committed calibration snapshot."""
            return plane(agent_name).rollback(commit_id, approved_by=approved_by)

    return mcp


def serve_control_mcp(
    root: str | Path = ".",
    *,
    agent_name: str | None = None,
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8765,
    allow_client_writes: bool = False,
) -> None:
    mcp = build_control_mcp(root, agent_name=agent_name, allow_client_writes=allow_client_writes)
    if transport == "stdio":
        mcp.run()
    elif transport == "streamable-http":
        mcp.run(
            transport="streamable-http",
            host=host,
            port=int(port),
            stateless_http=True,
            json_response=True,
        )
    else:
        raise ValueError("transport must be stdio or streamable-http")
