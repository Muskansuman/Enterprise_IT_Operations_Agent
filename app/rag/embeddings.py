"""Embedding providers.

`SentenceTransformerEmbedder` is used when the package and model are available
(set EMBEDDING_MODEL). Otherwise `LsaEmbedder` (TF-IDF + truncated SVD,
L2-normalised) gives an offline, deterministic dense baseline so the pipeline
and its evaluation run anywhere, including CI without model downloads.
"""
from __future__ import annotations

import os
from typing import Protocol

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> np.ndarray: ...


class LsaEmbedder:
    name = "lsa-tfidf-svd"

    def __init__(self, corpus: list[str], dims: int = 64):
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
        tfidf = self.vectorizer.fit_transform(corpus)
        n = min(dims, tfidf.shape[0] - 1, tfidf.shape[1] - 1)
        self.svd = TruncatedSVD(n_components=max(n, 2), random_state=7).fit(tfidf)

    def embed(self, texts: list[str]) -> np.ndarray:
        v = self.svd.transform(self.vectorizer.transform(texts))
        # Concatenate the raw TF-IDF signal so rare exact terms still count.
        raw = self.vectorizer.transform(texts).toarray()
        v = np.hstack([v, raw])
        norms = np.linalg.norm(v, axis=1, keepdims=True)
        return v / np.where(norms == 0, 1, norms)


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # optional dependency
        self.model = SentenceTransformer(model_name)
        self.name = model_name

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True))


def default_embedder(corpus: list[str]) -> Embedder:
    model = os.environ.get("EMBEDDING_MODEL")
    if model:
        try:
            return SentenceTransformerEmbedder(model)
        except Exception:  # missing package or model: fall back, keep running offline
            pass
    return LsaEmbedder(corpus)
