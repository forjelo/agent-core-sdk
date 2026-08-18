---
sidebar_position: 4
---
# LLM routing

The router chooses models by **responsibility** rather than model ranking.

```text
summarize    -> context compressor
research     -> research/retrieval model
runtime      -> normal operating model
architecture -> rare architecture model
```

The intended topology in this repository is:

```text
DeepSeek V4      -> context compression
Gemini 3.6 Flash -> research synthesis
Kimi K3          -> normal runtime
Fable 5          -> rare architecture calls
```

A sub-agent can bind to a semantic route without duplicating provider configuration:

```python
researcher = agent.spawn(
    role="researcher",
    route="research",
    objective="Investigate X",
)
```

Architecture isolation remains explicit: the architecture model receives the operator request plus a compressed history capsule rather than the raw project history/RAG/tool state.
