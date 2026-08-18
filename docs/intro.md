# Agent Core SDK

Agent Core SDK is a domain-neutral core for project-scoped AI agents. Version 0.7 adds a managed global home, profile shortcuts, interactive launch, AGENT.md identity files and zero-registration SKILL.md discovery while keeping project state isolated.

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
