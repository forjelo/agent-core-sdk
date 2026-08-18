# Named agents

A named agent is a lightweight profile over the shared Agent Core project runtime.

```text
agents/<name>/
├── agent.toml
├── AGENT.md
└── prompts/
```

The profile controls its display name, prompt version, skill bindings, MCP bindings, generic settings and sub-agent fan-out limits. Providers, Vault, RAG state and durable project memory stay project-scoped.

## Commands

```bash
agentcore agent create researcher --use
agentcore agent list
agentcore agent show
agentcore agent config set temperature 0.2
agentcore agent config set spawn.max_children 4
```

Run a non-default agent with `agentcore run --agent researcher "..."`.
