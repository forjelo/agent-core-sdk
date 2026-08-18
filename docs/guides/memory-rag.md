---
sidebar_position: 5
---
# Memory, RAG and graph

## Project/session memory

`MemoryStore` uses SQLite WAL and isolates memory by `project_id` and `session_id`.

```python
project.inject("architecture", "Events use NATS", priority=100)
```

Persistent injected context is visible across sessions in that project. Session-scoped memory remains isolated.

## Vector retrieval

`RagEngine` uses SentenceTransformers embeddings with FAISS.

```python
from agentcore import RagEngine

rag = RagEngine(".agentcore/rag")
rag.add("doc:1", "service A publishes event X", {"graph_node": "service:A"})
rag.persist()
```

## Directed RagGraph

```python
rag.graph.upsert_node("service:A", kind="service")
rag.graph.upsert_node("event:X", kind="event")
rag.graph.link("service:A", "event:X", "publishes")
rag.persist()
```

Graph neighborhoods can orient vector retrieval rather than treating every chunk as structurally equivalent.
