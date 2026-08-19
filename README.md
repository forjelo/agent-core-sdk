# Agent Core SDK v0.9.3

A domain-neutral Python core for building and operating project-scoped AI agents. Agent Core owns durable sessions, SQLite-WAL memory, FAISS/RagGraph retrieval, semantic LLM routing, Vault boundaries, MCP registration, Playwright, background tasks, sub-agents and an administrative Control MCP. Specialist behavior stays outside the core.

## Install

From an extracted release or clone:

```bash
./install.sh
```

Or into an existing virtualenv:

```bash
python -m pip install -e ".[browser,mcp,ui]"
python -m playwright install chromium
```

Inside a project:

```bash
agentcore setup meu-agente
agentcore doctor
agentcore
```

`setup` creates/migrates the project and registers a global profile under `~/.agentcore`, so the agent can later be launched from any directory with:

```bash
agentcore -p meu-agente
```


## v0.9: Visual-first Open WebUI console

AgentCore can now appear in Open WebUI as an OpenAI-compatible agent gateway. Every named agent is a selectable model, each Open WebUI chat maps to its own durable AgentCore session, and the authenticated Control MCP can be added once for conversational administration.

```bash
pip install -e ".[browser,mcp,ui]"
agentcore ui up --pull
# open http://localhost:3000
```

To allow explicitly confirmed chat writes (create/clone/rename agents, commit calibrations, skills/MCP changes):

```bash
agentcore ui down
agentcore ui up --allow-client-writes
```

The model connection is preconfigured automatically. For the one-time Control MCP registration, run `agentcore ui info`, then use `agentcore gateway key --show` as the Bearer token in Open WebUI. Vault plaintext is never exposed.

Useful visual-stack commands:

```bash
agentcore ui status
agentcore ui info
agentcore ui down
```

## v0.8: Agent Control Plane

v0.8 adds a control/calibration surface designed for ChatGPT, Claude and other MCP clients.

The default lifecycle is intentionally staged:

```text
inspect -> propose -> evaluate -> human approve -> commit -> rollback if needed
```

Inspect locally:

```bash
agentcore calibrate inspect
agentcore calibrate list
```

Run the control MCP over stdio:

```bash
agentcore control serve
```

Or local Streamable HTTP:

```bash
agentcore control serve --transport streamable-http
# http://127.0.0.1:8765/mcp
```

By default the MCP exposes only read/proposal/evaluation tools. Approval, commit and rollback stay local:

```bash
agentcore calibrate evaluate cal_xxx
agentcore calibrate approve cal_xxx
agentcore calibrate commit cal_xxx
agentcore calibrate rollback cc_xxx
```

Only if the MCP host guarantees explicit user confirmation should write tools be enabled:

```bash
agentcore control serve --transport streamable-http --allow-client-writes
```

The control plane has **no Vault plaintext/read-secret tool**. Provider inspection reports only credential reference names and configured/not-configured state. Cold/recovery material is non-addressable by the control API.

## What can be calibrated

Durable proposals can change supported agent behavior without hand-editing runtime code:

- `AGENT.md` / system prompt, with prompt-history snapshots.
- RAG knobs such as `rag.top_k` and `rag.graph_depth`.
- Memory context windows such as `memory.recent_limit` and `memory.context_limit`.
- Semantic model routes and provider model IDs.
- Per-agent config and spawn limits.
- Agent/project `SKILL.md` files.
- MCP definitions and per-agent MCP attachments using `secret_refs`, never inline secret values.

RAG/memory calibration is wired into the kernel: the configured retrieval and memory limits are used when each turn builds context.

## Named agents

A project can contain multiple named agents sharing project infrastructure while keeping prompts, skills, MCP bindings and settings independent.

```bash
agentcore agent create researcher
agentcore agent create worker
agentcore agent list
agentcore agent use researcher
```

The active identity is an ordinary Markdown file:

```text
agents/<name>/AGENT.md
```

Version it explicitly:

```bash
agentcore prompt status
agentcore prompt version -m "better planning policy"
agentcore prompt list
agentcore prompt checkout v001
```

## Skills

Agent-local skills are zero-registration:

```text
agents/<agent>/skills/<skill>/SKILL.md
```

They are discovered automatically. CLI helpers remain available:

```bash
agentcore skills list
agentcore skills search research
agentcore skills install ./my-skill
agentcore skills remove my-skill
```

## MCP integrations

Register normal runtime MCPs:

```bash
agentcore mcp add filesystem \
  --command npx \
  --arg=-y \
  --arg @modelcontextprotocol/server-filesystem
```

Remote MCPs store secret reference names only:

```bash
agentcore mcp add research-api \
  --transport http \
  --url https://example.test/mcp \
  --secret-ref RESEARCH_API_TOKEN
```

The administrative Control MCP is separate from runtime MCPs and should be granted only to trusted operator clients.

## Vault

```bash
agentcore vault init
agentcore vault set DEEPSEEK_API_KEY
agentcore vault set GEMINI_API_KEY
agentcore vault set ORCAROUTER_API_KEY
agentcore vault set ANTHROPIC_API_KEY
agentcore vault list
```

Secret values are encrypted in SQLite with Fernet. Agent-facing integrations carry `SecretRef`; plaintext is resolved only inside narrow runtime injection boundaries. `.agentcore/` and `.env` are forced into `.gitignore` by scaffolding.

## Core runtime

- SQLite WAL project/session memory and context injection.
- SentenceTransformers + FAISS retrieval.
- Directed persistent RagGraph.
- Named agent profiles and versioned `AGENT.md`.
- Zero-registration `SKILL.md` discovery.
- MCP runtime registry plus administrative Control MCP.
- Fernet Vault + OS keyring + `SecretRef` boundary.
- Responsibility-based `LLMRouter`.
- Session-isolated Playwright runtime.
- Persistent background tasks with recovery/retry/cancel.
- Real sub-agent sessions with budgets and fan-out guardrails.
- Persistent calibration proposals, evaluation, approval, commit audit and rollback.

## Useful CLI

```bash
agentcore
agentcore --help
agentcore doctor
agentcore control info
agentcore calibrate inspect
agentcore session list
agentcore memory inspect
agentcore tasks list
agentcore rag index .
```


## Platform-neutral runtime contract (v0.9.2)

The SDK no longer owns Kubernetes/GitOps topology. `contract/runtime.yaml` declares only the application contract: commands, ports, health endpoints, state semantics, expected configuration names, remote executor behavior and UI integration paths.

```text
AgentCore repo                    Platform/infra deploy
├─ code                           ├─ cluster/node placement
├─ Dockerfile                     ├─ labels/affinity/tolerations
├─ runtime contract               ├─ CPU/RAM/autoscaling
├─ health endpoints               ├─ central Vault/OpenBao + identity
└─ stateless executor protocol    ├─ storage/ingress/TLS
                                  └─ GitOps/ArgoCD/rollout
```

The logical execution split remains intact: durable session/RAG/SQLite state stays with the runtime, while `agentcore executor serve` is stateless and may run on interruptible capacity. Remote execution falls back locally when configured. No infrastructure-specific labels, ArgoCD Applications or Kubernetes Secret objects live in this repository.

The container workflow only builds/publishes the image. Image promotion and deployment pinning belong to the platform CI/CD. See `docs/runtime-contract.md`.

## Open source

Apache-2.0 licensed. The repository includes tests, Docusaurus docs, GitHub CI/Pages workflows, Dependabot, contribution/security policies and PyPI release scaffolding.
