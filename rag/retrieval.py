"""Hybrid retrieval that only ever learns from text the caller may read.

Retriever.search does three things, in this order:
  1. Ask the store for the chunks this role may read (SQL join on chunk_roles).
  2. Rank those chunks with an index built from those chunks alone.
  3. Fuse the rankings with reciprocal rank fusion and return the top k.

A forbidden chunk never reaches a ranker. It also never reaches the word statistics, so adding,
editing or deleting it cannot change what this caller sees.
"""
from __future__ import annotations

import math
import re
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
from rank_bm25 import BM25Okapi
from sklearn.feature_extraction.text import TfidfVectorizer

from .store import Chunk, Store

MODES = ("bm25", "vector", "hybrid")
MAX_CACHED_INDEXES = 32
STOPWORDS = frozenset("""a an and are as at be but by can do does for from has have how i if in is it its
me my of on or our that the their there they this to was we what when where which who will with you your""".split())


def _stem(token: str) -> str:
    """Very light suffix stripping, so "harassed" and "harassment" share a token."""
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        token = token[:-1]
    for suffix in ("ment", "ing", "ed"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS]


def reciprocal_rank_fusion(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """score(d) = sum over rankings of 1 / (k + rank). Rank starts at 1."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float       # ranking score for the chosen mode. Only comparable within one query.
    confidence: float  # share of the query's IDF weight found in the chunk, 0 to 1. Refusal gate.


class PermittedIndex:
    """Everything the rankers know, built from one permitted set of chunks and nothing else."""

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        tokens = [tokenize(c.search_text) for c in chunks]
        self.bm25 = BM25Okapi(tokens)
        self.token_sets = [set(t) for t in tokens]
        self.document_count: dict[str, int] = {}
        for token_set in self.token_sets:
            for token in token_set:
                self.document_count[token] = self.document_count.get(token, 0) + 1
        self.fit_vectors([c.search_text for c in chunks])

    def fit_vectors(self, texts: list[str]) -> None:
        """Character n-gram TF-IDF. It matches word variants that exact tokens miss.

        No max_features: that cut picks among tied n-grams with an unstable sort, so the ranking
        depended on the CPU. See docs/benchmarks.md.
        """
        self.vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        self.vectorizer.fit(texts)
        self.matrix = self.vectorizer.transform([c.search_text for c in self.chunks])

    def bm25_scores(self, query: str) -> np.ndarray:
        return np.asarray(self.bm25.get_scores(tokenize(query)))

    def vector_scores(self, query: str) -> np.ndarray:
        return (self.matrix @ self.vectorizer.transform([query]).T).toarray().ravel()

    def coverage(self, query: str) -> np.ndarray:
        """Per chunk: IDF-weighted fraction of query terms present. Unknown terms weigh most."""
        n = len(self.chunks)
        idf = {}
        for t in sorted(set(tokenize(query))):  # sorted, so the float sum does not depend on hash order
            df = self.document_count.get(t, 0)
            idf[t] = math.log(1 + (n - df + 0.5) / (df + 0.5))
        total = sum(idf.values())
        if total == 0:
            return np.zeros(n)
        return np.array([sum(w for t, w in idf.items() if t in ts) / total for ts in self.token_sets])

    def ranking(self, scores: np.ndarray) -> list[str]:
        """Best first. Rounding hides last-digit float noise; equal scores order by chunk id."""
        scores = np.round(scores, 9)
        order = sorted(range(len(self.chunks)), key=lambda i: (-scores[i], self.chunks[i].chunk_id))
        return [self.chunks[i].chunk_id for i in order if scores[i] > 0]


class Retriever:
    def __init__(self, store: Store):
        self.store = store
        self._cache: OrderedDict[tuple, PermittedIndex] = OrderedDict()

    def permitted_chunks(self, role: str | None) -> list[Chunk]:
        """Read from the database on every request, so a permission change applies to the next one."""
        return self.store.chunks_for_role(role)

    def build_index(self, chunks: list[Chunk]) -> PermittedIndex:
        return PermittedIndex(chunks)

    def index_for(self, chunks: list[Chunk]) -> PermittedIndex:
        """Cached by the permitted ids and text, not by role. An edit or a revocation is a new key."""
        key = tuple((c.chunk_id, c.search_text) for c in chunks)
        if key not in self._cache:
            self._cache[key] = self.build_index(chunks)
        self._cache.move_to_end(key)
        index = self._cache[key]
        while len(self._cache) > MAX_CACHED_INDEXES:
            self._cache.popitem(last=False)
        return index

    def search(self, query: str, role: str | None, k: int = 5, mode: str = "hybrid") -> list[Hit]:
        return self.rank(query, self.permitted_chunks(role), k, mode)

    def rank(self, query: str, chunks: list[Chunk], k: int = 5, mode: str = "hybrid") -> list[Hit]:
        """Rank chunks that have already passed the permission filter."""
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if not chunks or not query.strip():
            return []
        index = self.index_for(chunks)
        rankings = []
        if mode in ("bm25", "hybrid"):
            rankings.append(index.ranking(index.bm25_scores(query)))
        if mode in ("vector", "hybrid"):
            rankings.append(index.ranking(index.vector_scores(query)))
        coverage = index.coverage(query)
        by_id = {c.chunk_id: (c, float(coverage[i])) for i, c in enumerate(chunks)}
        return [Hit(by_id[cid][0], score, by_id[cid][1]) for cid, score in reciprocal_rank_fusion(rankings)[:k]]
