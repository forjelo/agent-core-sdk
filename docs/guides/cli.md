# CLI and profiles

v0.7 makes the CLI the normal product interface while preserving the Python SDK underneath.

```bash
agentcore setup
agentcore
```

## Global profiles

Profiles are friendly shortcuts to a project + named agent pair.

```bash
agentcore profile list
agentcore profile use work
agentcore -p work
```

The registry is stored in `~/.agentcore` (or `AGENTCORE_HOME`). Project state does not move there.

## Named agents

```bash
agentcore agent create researcher
agentcore agent list
agentcore agent use researcher
agentcore agent show
agentcore agent config set temperature 0.2
```

## Identity/system prompt

```bash
agentcore prompt path
agentcore prompt status
agentcore prompt version -m "planning update"
agentcore prompt list
agentcore prompt checkout v001
```

## Skills

Agent-local `SKILL.md` files require no registration:

```text
agents/researcher/skills/web-research/SKILL.md
```

CLI management:

```bash
agentcore skills list
agentcore skills search research
agentcore skills install ./web-research
agentcore skills remove web-research
```

The legacy versioned YAML skill commands (`agentcore skill ...`) remain supported.

## Models and config

```bash
agentcore model
agentcore model set runtime kimi
agentcore config show
agentcore config get router.runtime
agentcore config set features.playwright false
```

## MCPs

```bash
agentcore mcp add filesystem --command npx --arg=-y --arg @modelcontextprotocol/server-filesystem
agentcore mcp list
agentcore mcp remove filesystem
```

Use `--secret-ref NAME` for Vault-backed credential dependencies. Never place secret values in MCP config.

## Migration

Running `agentcore setup` in a v0.6 project preserves `.agentcore/`, keeps the old `system.md` file, copies it to the active `AGENT.md`, and registers the agent as a global profile.
