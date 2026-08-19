---
sidebar_position: 1
---
# Architecture

<div className="ac-doc-hero">
  <span className="ac-kicker">CORE BOUNDARIES</span>
  <p>AgentCore is intentionally domain-neutral: specialists provide identity and capability; the kernel provides durable context, execution primitives and governed administration.</p>
</div>

<div className="ac-flow">
  <div><span>CLIENT</span><strong>CLI · Open WebUI · MCP</strong></div>
  <div><span>SPECIALIST</span><strong>AGENT.md · SKILL.md · tools</strong></div>
  <div><span>KERNEL</span><strong>Sessions · RAG · router · tasks</strong></div>
  <div><span>EXECUTION</span><strong>Local or remote stateless worker</strong></div>
</div>

```text
Operator LLM / CLI
  │
  ├─ Control MCP
  │    └─ inspect → propose → evaluate → approve → commit → rollback
  │
Specialist package
  ├─ AGENT.md / SKILL.md / runtime MCP / tools
  │
  ▼
AgentKernel
  ├─ ProjectContext
  ├─ MemoryStore (SQLite WAL)
  ├─ RAG (SentenceTransformers + FAISS)
  ├─ RagGraph (directed graph)
  ├─ LLMRouter
  ├─ AgentVault / SecretRef
  ├─ TaskScheduler
  └─ SubAgentManager
```

A project owns durable context. A main agent has a project session. Every sub-agent receives another real session within the same project, so child work is isolated while project-scoped knowledge remains shareable.

The Control MCP is an **operator boundary**, not a normal agent capability. It can inspect redacted state and create durable calibration proposals, but it has no secret-decryption surface. Default MCP mode cannot approve or commit its own proposals.

Calibration metadata and reversible managed-state snapshots live in `.agentcore/control.sqlite3` using SQLite WAL.

Background work is stored as `kind + JSON payload` rather than a serialized Python callable. That allows a process to restart, re-register handlers, and resume queued/interrupted work.
