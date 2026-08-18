# v0.8 developer experience

Agent Core separates global UX, project state and operator control.

## Global home

`~/.agentcore` (or `AGENTCORE_HOME`) stores profile shortcuts and optional global skills. Durable project sessions, RAG, Vault and calibration state remain project-scoped under `.agentcore/`.

```bash
agentcore config home
agentcore profile list
```

## Setup and launch

```bash
agentcore setup software-engineer
agentcore doctor
agentcore
```

From anywhere:

```bash
agentcore -p software-engineer
```

## AGENT.md

Each named agent uses `agents/<name>/AGENT.md` as its editable identity/system prompt. Prompt history remains under `agents/<name>/prompts/`.

## SKILL.md

Any `agents/<agent>/skills/<skill>/SKILL.md` is discovered automatically.

## Operator calibration

v0.8 adds a separate operator surface:

```bash
agentcore control serve --transport streamable-http
agentcore calibrate inspect
```

The Control MCP can inspect/propose/evaluate without being able to read Vault plaintext. Mutating changes follow explicit approval and reversible commit semantics.
