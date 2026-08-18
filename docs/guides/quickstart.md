---
sidebar_position: 1
---
# Quickstart

## Install once

From an extracted release or clone:

```bash
./install.sh
```

Then inside the project that the agent will operate:

```bash
agentcore setup
agentcore doctor
```

`setup` creates or migrates the project, creates a named agent and registers a global profile under `~/.agentcore`.

## Credentials

```bash
agentcore vault init
agentcore vault set DEEPSEEK_API_KEY
agentcore vault set GEMINI_API_KEY
agentcore vault set ORCAROUTER_API_KEY
agentcore vault set ANTHROPIC_API_KEY
```

## Run

Interactive:

```bash
agentcore
```

From anywhere using a profile:

```bash
agentcore -p meu-agente
```

One-shot:

```bash
agentcore -p meu-agente run "Hello"
```

The editable identity/system prompt is `agents/meu-agente/AGENT.md`. Project memory, RAG, sessions and encrypted credentials remain under the project's `.agentcore/` directory.

## Control MCP

Inspect/calibrate the selected profile from an operator LLM or locally:

```bash
agentcore control serve --transport streamable-http
agentcore calibrate inspect
```

The HTTP server binds to `127.0.0.1:8765` by default. Approval/commit/rollback remain local unless client writes are explicitly enabled.
