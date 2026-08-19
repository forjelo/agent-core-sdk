---
sidebar_position: 2
---
# Agent Control MCP and calibration

<div className="ac-doc-hero">
  <span className="ac-kicker">HUMAN-GOVERNED CONTROL PLANE</span>
  <p>Let trusted operator LLMs inspect and improve an agent without giving them raw filesystem access, Vault plaintext or permission to silently rewrite the runtime.</p>
</div>

<div className="ac-flow">
  <div><span>01</span><strong>Inspect</strong></div>
  <div><span>02</span><strong>Propose + evaluate</strong></div>
  <div><span>03</span><strong>Human approval</strong></div>
  <div><span>04</span><strong>Commit or rollback</strong></div>
</div>

v0.8 exposes an administrative MCP surface so trusted operator LLMs can inspect and calibrate an Agent Core agent without being given direct filesystem or Vault access.

## Security model

The default MCP mode is deliberately read/propose-only:

```text
inspect -> propose -> evaluate
                     |
                     v
               local approval
                     |
                     v
                   commit
                     |
                     v
                 rollback
```

There is no `get_secret`, Vault-decrypt, recovery-key, Fernet-key or private-key tool. Provider status exposes only the secret reference name and whether that reference exists.

Memory/prompt samples returned to operator LLMs pass through secret-pattern redaction before leaving the control plane.

## Start locally

stdio:

```bash
agentcore control serve
```

Streamable HTTP:

```bash
agentcore control serve --transport streamable-http
```

The local HTTP endpoint is:

```text
http://127.0.0.1:8765/mcp
```

Agent Core refuses non-loopback unauthenticated binds by default. Production/public MCP access should be placed behind authenticated HTTPS rather than exposing this local server directly.

## Claude Code

With the local HTTP server running, an example local registration is:

```bash
claude mcp add --transport http agentcore http://127.0.0.1:8765/mcp
```

## Tool surface

Default MCP tools include:

- `agent_inspect`
- `agent_rag_inspect`
- `agent_memory_inspect`
- `agent_prompt_inspect`
- `agent_calibration_propose`
- `agent_calibration_evaluate`
- `agent_calibration_status`
- `agent_calibration_list`

If and only if the MCP host provides trustworthy explicit user confirmation, launch with:

```bash
agentcore control serve --transport streamable-http --allow-client-writes
```

That additionally exposes approval, commit and rollback tools.

## Local operator lifecycle

Create/evaluate proposals through MCP, then approve locally:

```bash
agentcore calibrate list
agentcore calibrate show cal_xxx
agentcore calibrate evaluate cal_xxx
agentcore calibrate approve cal_xxx --by matheus
agentcore calibrate commit cal_xxx
```

Rollback uses the commit ID:

```bash
agentcore calibrate rollback cc_xxx --by matheus
```

Each commit stores before/after managed configuration snapshots in `.agentcore/control.sqlite3` using SQLite WAL.

## Supported calibration actions

A proposal is a list of structured actions, for example:

```json
[
  {"action": "project.config.set", "key": "rag.top_k", "value": 6},
  {"action": "project.config.set", "key": "memory.recent_limit", "value": 20},
  {"action": "router.route.set", "route": "research", "provider": "gemini"}
]
```

Supported classes include prompt replacement, safe RAG/memory/policy settings, per-agent config, semantic routes, provider model IDs, skills and MCP definitions/attachments. Inline credential material is rejected; MCP definitions may carry only `secret_refs` names.
