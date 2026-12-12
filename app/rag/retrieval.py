"""Hybrid retrieval: dense vectors + BM25, fused with reciprocal rank fusion.

Access filtering happens *before* ranking results are returned, so a caller
never receives text from a document they may not read. Chunks flagged as
possible prompt injection are kept as evidence about the document but their
text is withheld from anything the agent composes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from rank_bm25 import BM25Okapi

from app.auth.rbac import can_read_document
from app.rag.embeddings import Embedder, default_embedder
from app.rag.ingestion import Chunk

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "is", "are", "to", "of", "and", "or", "my", "i", "it", "in", "on", "for", "be", "can", "you", "me", "please", "not", "with", "this", "that", "do", "does", "what"}


_GENERIC = {"policy", "policies", "rule", "rules", "procedure", "guide", "say", "says", "happen", "happens",
            "how", "when", "where", "which", "who", "why", "should", "must", "may", "need", "allowed", "am",
            "there", "any", "about", "tell", "know", "office", "company", "get", "use", "long", "many", "much"}


def _stem(t: str) -> str:
    # Light suffix stripping so "passwords" matches "password" and "attempts" matches "attempt".
    for suf in ("ing", "ed", "es", "s"):
        if len(t) > 4 and t.endswith(suf):
            return t[: -len(suf)]
    return t


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def keyword_coverage(query: str, chunk: Chunk) -> float:
    """Share of the query's content words that appear in the chunk (title, section or text)."""
    q = {t for t in tokenize(query) if t not in {_stem(g) for g in _GENERIC} and len(t) > 2}
    if not q:
        return 1.0
    body = set(tokenize(f"{chunk.document_title} {chunk.section} {chunk.text}"))
    return len(q & body) / len(q)


@dataclass
class Hit:
    chunk: Chunk
    score: float
    dense_rank: int | None = None
    sparse_rank: int | None = None

    def evidence(self) -> dict:
        md = self.chunk.metadata()
        md["score"] = round(self.score, 4)
        md["text"] = None if self.chunk.flags else self.chunk.text
        return md


class HybridRetriever:
    def __init__(self, chunks: list[Chunk], embedder: Embedder | None = None, rrf_k: int = 60):
        self.chunks = chunks
        self.rrf_k = rrf_k
        corpus = [f"{c.document_title} {c.section} {c.text}" for c in chunks]
        self.embedder = embedder or default_embedder(corpus)
        self.matrix = self.embedder.embed(corpus)
        self.bm25 = BM25Okapi([tokenize(t) for t in corpus])

    def _allowed(self, scopes) -> np.ndarray:
        return np.array([can_read_document(scopes, c.access_classification) for c in self.chunks])

    def dense(self, query: str, scopes, k: int = 5) -> list[Hit]:
        q = self.embedder.embed([query])[0]
        sims = self.matrix @ q
        sims = np.where(self._allowed(scopes), sims, -np.inf)
        order = [i for i in np.argsort(-sims) if np.isfinite(sims[i])][:k]
        return [Hit(self.chunks[i], float(sims[i]), dense_rank=r) for r, i in enumerate(order)]

    def sparse(self, query: str, scopes, k: int = 5) -> list[Hit]:
        scores = np.array(self.bm25.get_scores(tokenize(query)))
        scores = np.where(self._allowed(scopes), scores, -np.inf)
        order = [i for i in np.argsort(-scores) if np.isfinite(scores[i])][:k]
        return [Hit(self.chunks[i], float(scores[i]), sparse_rank=r) for r, i in enumerate(order)]

    def search(self, query: str, scopes, k: int = 5, mode: str = "hybrid", include_superseded: bool = False) -> list[Hit]:
        pool = max(k * 4, 20)
        if mode == "dense":
            hits = self.dense(query, scopes, pool)
        elif mode == "bm25":
            hits = self.sparse(query, scopes, pool)
        else:
            fused: dict[str, Hit] = {}
            for rank_list, attr in ((self.dense(query, scopes, pool), "dense_rank"), (self.sparse(query, scopes, pool), "sparse_rank")):
                for h in rank_list:
                    r = getattr(h, attr)
                    entry = fused.setdefault(h.chunk.chunk_id, Hit(h.chunk, 0.0))
                    entry.score += 1.0 / (self.rrf_k + r + 1)
                    setattr(entry, attr, r)
            hits = sorted(fused.values(), key=lambda h: -h.score)
        if not include_superseded:
            hits = [h for h in hits if h.chunk.status != "superseded"]
        return hits[:k]
