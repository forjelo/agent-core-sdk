# Changelog


## 0.9.3

- Rebuilt the Docusaurus experience as a product-grade documentation surface with a visual landing page, dark/light themes, explicit navigation groups, richer code/document styling and local visual assets.
- Added first-class navigation for Control MCP, Open WebUI, runtime architecture, memory/RAG, router and Vault.
- Updated the GitHub Pages docs workflow to Node 24 and `actions/upload-pages-artifact@v4`.
- Kept runtime behavior and the platform-neutral deployment contract unchanged from v0.9.2.

## 0.9.2

- Replaced infrastructure-specific Helm/ArgoCD manifests with `contract/runtime.yaml`.
- Removed node labels/selectors, GitOps pinning and Kubernetes Secret/ExternalSecret assumptions from the SDK repository.
- Container CI now builds/publishes only; image promotion and deployment remain platform-owned.
- Added `AGENTCORE_CONTROL_MCP_URL` so infrastructure can choose Control MCP topology without patching AgentCore.
- Preserved the v0.9.1 stateless executor, interruption tolerance and local fallback semantics without dictating where workloads run.
- Documented the ownership boundary between AgentCore and the platform's central Vault/OpenBao, workload identity, storage, ingress and rollout systems.

## 0.9.1

- Added two-node K3s/Helm deployment topology: stateful runtime + Open WebUI on the regular node, stateless executor on Spot.
- Added authenticated stateless remote executor and `agentcore executor serve`.
- Agent turns can offload runtime/summarize/research model work to Spot while keeping SQLite WAL, RAG and session state on the regular node.
- Spot executor failure automatically falls back to the local router by default; architecture/Fable remains local unless explicitly enabled.
- Added Kubernetes environment-secret fallback without exporting Vault plaintext.
- Added Docker image, GHCR build workflow, immutable SHA image pinning and ArgoCD Application manifest.
- Added node-label bootstrap script using `forjelo.io/pool=core|spot`.


## 0.9.0

- Added an OpenAI-compatible AgentCore gateway with `/v1/models` and `/v1/chat/completions`.
- Named agents appear as `agentcore/<name>` models in Open WebUI.
- Added durable Open WebUI chat-id → AgentCore session mapping in SQLite WAL.
- Added `agentcore ui up|down|status|info` to manage a local Open WebUI visual stack.
- `ui up` preconfigures Open WebUI's OpenAI-compatible AgentCore connection and conversation headers.
- Added authenticated `/control/mcp` gateway bridge; the underlying Control MCP remains loopback-only.
- Added `agentcore serve` and `agentcore gateway key`.
- Added Control MCP agent lifecycle tools: list plus create/clone/rename/delete when explicit client writes are enabled.
- Existing calibration tools continue to manage prompts, RAG, memory, models, skills and MCP bindings with audit/rollback.

## 0.8.0

- Added the AgentCore administrative Control MCP for external operator LLMs such as ChatGPT/Claude MCP clients.
- Added staged calibration lifecycle: inspect -> propose -> evaluate -> explicit approval -> commit -> rollback.
- Added persistent SQLite-WAL `control.sqlite3` proposal/audit ledger and reversible configuration snapshots.
- Added `agentcore control serve/info` with stdio and local Streamable HTTP transports.
- Control MCP defaults to observe/propose/evaluate only; write tools require explicit `--allow-client-writes`.
- Refuse unauthenticated non-loopback HTTP binds unless the operator explicitly overrides the guard for use behind an authenticated proxy.
- Added redacted agent/RAG/memory/prompt/provider/skills/MCP inspection; no Vault plaintext or cold-secret export surface exists.
- Added calibration actions for prompt, RAG/memory/policy config, semantic routes, provider model IDs, skills and MCP bindings/definitions.
- Wired `rag.top_k`, `rag.graph_depth`, `memory.recent_limit` and `memory.context_limit` into actual kernel context construction.
- Added CLI `agentcore calibrate inspect/list/show/propose/evaluate/approve/reject/commit/rollback`.

## 0.6.0

- Added named agent profiles under `agents/<name>/agent.toml`.
- Moved the active per-agent system prompt to editable `agents/<name>/system.md`.
- Added per-agent system prompt snapshots with status/version/list/show/checkout CLI commands.
- Added `agentcore setup <name>` one-command scaffolding and v0.5 prompt migration.
- Added `agent create/list/show/use` and generic per-agent config editing.
- Added `skill add/remove/list/show` with shared skill definitions and per-agent bindings.
- Added `mcp add/remove/list` with shared `mcp/servers.toml`, per-agent bindings and Vault secret references.
- `agentcore run` now supports `--agent <name>`.
- Loaded agent skills/config/MCP bindings into the runtime context automatically.
- Included the Python 3.13 Playwright `doctor` shutdown fix from v0.5.1.

## 0.5.1

- Fix `agentcore doctor` Playwright shutdown warnings on Python 3.13 by isolating the Chromium probe in a disposable subprocess.
- Keep Chromium installation validation without leaking Playwright connection tasks into the CLI process.

## 0.5.0

- Added `agentcore` CLI and non-destructive project scaffolder.
- Added Vault CLI (`init`, `set`, `list`) with hidden secret input and OS-keyring reuse.
- Added `doctor`, `run`, session/memory/task/MCP inspection commands.
- Added specialist composition scaffolding.
- Added `AgentApplication` / `load_application()` configuration loader.
- Added public Vault ref enumeration and session listing helpers.

## 0.4.0

- Persistent SQLite-WAL background task queue and worker scheduler.
- Recover interrupted tasks after runtime restart by rebinding handlers.
- Real child sessions for sub-agents with parent/child relationships.
- Sub-agent depth, child-count, concurrency and per-session request/token budgets.
- Semantic LLM route binding for sub-agents.
- Docusaurus documentation site and GitHub Actions for CI, Pages and PyPI releases.
- Apache-2.0 open-source project scaffolding.

## 0.3.0

- Gemini 3.6 Flash route defaults and configurable quota guards.
- Optional Playwright runtime with session-scoped browser state.
