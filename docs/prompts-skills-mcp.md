# Prompts, skills and MCPs

## System prompts

`AGENT.md` is the editable source of truth for each agent. Immutable snapshots are created by the CLI.

```bash
agentcore prompt path
agentcore prompt status
agentcore prompt version -m "reasoning policy update"
agentcore prompt list
agentcore prompt checkout v001
```

## Skills

Definitions are shared under `/skills`; bindings live in each agent profile.

```bash
agentcore skill add research
agentcore skill list
agentcore skill remove research
```

## MCPs

Definitions are shared in `mcp/servers.toml`; bindings are per agent.

```bash
agentcore mcp add filesystem --command npx --arg=-y --arg @modelcontextprotocol/server-filesystem
agentcore mcp list
agentcore mcp remove filesystem
```

Use `--secret-ref NAME` for credential dependencies. The configuration stores the Vault reference name, not plaintext credential material.
