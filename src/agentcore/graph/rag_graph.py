from __future__ import annotations
from pathlib import Path
import json
import networkx as nx

class RagGraph:
    """Persistent directed knowledge graph used to guide vector retrieval."""
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.graph = nx.MultiDiGraph()
        if self.path.exists(): self.load()

    def upsert_node(self, node_id: str, **attrs):
        self.graph.add_node(node_id, **attrs)

    def link(self, source: str, target: str, relation: str, weight: float=1.0, **attrs):
        self.graph.add_edge(source, target, relation=relation, weight=weight, **attrs)

    def neighbors(self, node_id: str, depth: int=1) -> set[str]:
        if node_id not in self.graph: return set()
        found={node_id}; frontier={node_id}
        for _ in range(depth):
            nxt=set()
            for n in frontier:
                nxt.update(self.graph.successors(n)); nxt.update(self.graph.predecessors(n))
            nxt -= found; found |= nxt; frontier=nxt
        return found

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data=nx.node_link_data(self.graph, edges="edges")
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def load(self):
        data=json.loads(self.path.read_text(encoding="utf-8"))
        self.graph=nx.node_link_graph(data, edges="edges", directed=True, multigraph=True)
