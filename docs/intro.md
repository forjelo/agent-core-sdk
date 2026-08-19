# Agent Core SDK

<div className="ac-doc-hero">
  <span className="ac-kicker">COMPOSABLE AGENT RUNTIME · v0.9.3</span>
  <p>Durable sessions, memory, RAG, semantic routing, tools, browser automation, remote execution and a human-governed control plane — without baking specialist behavior into the core.</p>
</div>

## Pick a path

<div className="ac-grid">
  <div className="ac-card"><strong>Build an agent</strong><p>Start with a named agent, AGENT.md identity and zero-registration skills.</p></div>
  <div className="ac-card"><strong>Operate visually</strong><p>Expose agents to Open WebUI and administer them conversationally through Control MCP.</p></div>
  <div className="ac-card"><strong>Understand the runtime</strong><p>See how sessions, memory, RAG, routing, tasks and executors compose.</p></div>
  <div className="ac-card"><strong>Deploy anywhere</strong><p>Consume the platform-neutral runtime contract from your own infrastructure layer.</p></div>
</div>

## Create an agent

```bash
agentcore setup meu-agente
agentcore doctor
agentcore run "Hello"
```

The active system prompt lives at `agents/meu-agente/AGENT.md`. You can version it independently:

```bash
agentcore prompt version -m "planning update"
agentcore prompt list
```

Attach specialist capabilities declaratively:

```bash
agentcore skill add research
agentcore mcp add filesystem --command npx --arg=-y --arg @modelcontextprotocol/server-filesystem
```

Use `agentcore agent create <name>` to add more agents to the same project and `agentcore agent use <name>` to select the default.

## Mental model

<div className="ac-flow">
  <div><span>IDENTITY</span><strong>AGENT.md + skills</strong></div>
  <div><span>CONTEXT</span><strong>Memory + RAG + graph</strong></div>
  <div><span>EXECUTION</span><strong>Router + tools + workers</strong></div>
  <div><span>CONTROL</span><strong>Inspect + calibrate + rollback</strong></div>
</div>

AgentCore owns those reusable primitives. Domain specialists stay outside the SDK and compose them.
