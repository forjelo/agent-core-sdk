# Open WebUI visual console

<div className="ac-doc-hero">
  <span className="ac-kicker">VISUAL-FIRST OPERATIONS</span>
  <p>Use Open WebUI as the everyday surface: named AgentCore agents show up as selectable models, while Control MCP turns chat into an audited administration console.</p>
</div>

<div className="ac-flow">
  <div><span>UI</span><strong>Open WebUI chat</strong></div>
  <div><span>API</span><strong>OpenAI-compatible gateway</strong></div>
  <div><span>CORE</span><strong>AgentKernel + durable session</strong></div>
  <div><span>ADMIN</span><strong>Control MCP</strong></div>
</div>

Agent Core v0.9 exposes named agents as OpenAI-compatible models and can run a local Open WebUI stack.

## Start

Install the UI extra once:

```bash
pip install -e ".[browser,mcp,ui]"
```

From any registered AgentCore project/profile:

```bash
agentcore ui up --pull
```

Open `http://localhost:3000`. Every named AgentCore agent appears as `agentcore/<name>` in the model selector.

`agentcore ui up` manages three pieces:

- AgentCore OpenAI-compatible gateway on port `8787`.
- AgentCore Control MCP on loopback port `8765`.
- Open WebUI in Docker on port `3000`.

The Open WebUI model connection is preconfigured using `OPENAI_API_BASE_URL`, `OPENAI_API_KEY` and `OPENAI_API_CONFIGS`. AgentCore also configures Open WebUI to forward chat identity so one WebUI chat maps to one durable AgentCore session.

## Add the Control MCP once

To configure agents by conversation, add the administrative tool server once:

1. Open **Admin Settings → External Tools**.
2. Add **MCP (Streamable HTTP)**.
3. URL: run `agentcore ui info` and copy the Control MCP URL.
4. Auth: **Bearer**.
5. Token: run `agentcore gateway key --show` locally and paste it into Open WebUI.

By default the Control MCP is read/propose/evaluate only. To allow chat-confirmed mutations such as creating agents, committing prompt changes, adding skills or attaching MCPs, restart with:

```bash
agentcore ui down
agentcore ui up --allow-client-writes
```

Only approve write tool calls you actually intend to apply. Vault plaintext and cold/recovery material are never exposed by the Control MCP.

## Use from chat

After enabling the Control MCP for the chat, requests can be conversational:

```text
Create an agent called researcher with a concise research-focused system prompt.
```

```text
Add a skill called source-evaluation that requires primary sources and explicit uncertainty.
```

```text
Inspect the RAG configuration and propose a lower-latency calibration. Show me the diff before applying it.
```

Agent creation/cloning/rename/delete are available only when `--allow-client-writes` is enabled. Prompt/RAG/memory/model/skills/MCP calibration retains the staged proposal/evaluation/audit/rollback flow.

## Session mapping

AgentCore consumes Open WebUI's `X-OpenWebUI-Chat-Id` header. Each UI conversation therefore maps to a distinct AgentCore session stored in SQLite WAL. Multiple chats with the same agent do not share session history accidentally, while project-scoped context remains shared as designed.

## Operations

```bash
agentcore ui status
agentcore ui info
agentcore ui down
```

Logs live under `.agentcore/ui/` and Open WebUI data is kept in the Docker volume `agentcore-open-webui`.
