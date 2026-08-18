from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json, numpy as np
from agentcore.graph.rag_graph import RagGraph

@dataclass
class Hit:
    id: str
    text: str
    score: float
    metadata: dict

class RagEngine:
    """FAISS + SentenceTransformers retrieval, optionally graph-guided."""
    def __init__(self, state_dir: str | Path, model_name: str="sentence-transformers/all-MiniLM-L6-v2"):
        self.state_dir=Path(state_dir); self.state_dir.mkdir(parents=True, exist_ok=True)
        self.model_name=model_name; self._model=None; self._index=None; self.docs=[]
        self.graph=RagGraph(self.state_dir / "rag_graph.json")
        self._load()

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model=SentenceTransformer(self.model_name)
        return self._model

    def _faiss(self):
        import faiss
        return faiss

    def _load(self):
        meta=self.state_dir/"documents.json"
        if meta.exists(): self.docs=json.loads(meta.read_text(encoding="utf-8"))
        idx=self.state_dir/"vectors.faiss"
        if idx.exists(): self._index=self._faiss().read_index(str(idx))

    def _embed(self, texts: list[str]) -> np.ndarray:
        arr=np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype="float32")
        return arr

    def add(self, doc_id: str, text: str, metadata: dict|None=None):
        vec=self._embed([text])
        if self._index is None: self._index=self._faiss().IndexFlatIP(vec.shape[1])
        self._index.add(vec)
        self.docs.append({"id":doc_id,"text":text,"metadata":metadata or {}})

    def persist(self):
        if self._index is not None: self._faiss().write_index(self._index, str(self.state_dir/"vectors.faiss"))
        (self.state_dir/"documents.json").write_text(json.dumps(self.docs), encoding="utf-8")
        self.graph.save()

    def search(self, query: str, k: int=8, anchor_nodes: list[str]|None=None, graph_depth: int=1) -> list[Hit]:
        if self._index is None or not self.docs: return []
        q=self._embed([query]); scores, ids=self._index.search(q, min(max(k*4, k), len(self.docs)))
        allowed=None
        if anchor_nodes:
            allowed=set()
            for n in anchor_nodes: allowed |= self.graph.neighbors(n, graph_depth)
        hits=[]
        for score, idx in zip(scores[0], ids[0]):
            if idx < 0: continue
            d=self.docs[int(idx)]
            node=d["metadata"].get("graph_node")
            if allowed is not None and node not in allowed: continue
            hits.append(Hit(d["id"], d["text"], float(score), d["metadata"]))
            if len(hits)>=k: break
        return hits
