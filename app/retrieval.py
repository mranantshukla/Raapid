"""Embeddings and the in-memory vector index.

Default embedder: deterministic hashed TF-IDF over word unigrams and bigrams (numpy only). It runs offline and
produces identical rankings on every run, which the evaluation suite relies on. It is lexical, so it misses
paraphrases that share no words with the query.

Optional embedder: Sentence Transformers (`EMBEDDING_PROVIDER=sentence_transformers`). It is imported lazily and is
NOT exercised by the test suite in this repository, because the model download is not part of the offline setup.
"""

from __future__ import annotations

import math
import re
import zlib
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from app.models import Chunk, RetrievedChunk
from app.text_utils import content_tokens


class Embedder(Protocol):
    name: str

    def fit(self, texts: list[str]) -> None: ...

    def embed(self, texts: list[str]) -> np.ndarray: ...


class HashingTfidfEmbedder:
    name = "hashing_tfidf"

    def __init__(self, dim: int = 4096):
        self.dim = dim
        self.idf = np.ones(dim, dtype=np.float32)

    @staticmethod
    def _features(text: str) -> list[str]:
        toks = content_tokens(text)
        return toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]

    def _bucket(self, feature: str) -> int:
        # crc32 is stable across processes; Python's hash() is salted per process and must not be used here.
        return zlib.crc32(feature.encode("utf-8")) % self.dim

    def fit(self, texts: list[str]) -> None:
        df = np.zeros(self.dim, dtype=np.float32)
        for text in texts:
            buckets = {self._bucket(f) for f in self._features(text)}
            for b in buckets:
                df[b] += 1
        n = max(1, len(texts))
        self.idf = (np.log((1 + n) / (1 + df)) + 1.0).astype(np.float32)

    def embed(self, texts: list[str]) -> np.ndarray:
        matrix = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            counts: dict[int, int] = {}
            for feat in self._features(text):
                b = self._bucket(feat)
                counts[b] = counts.get(b, 0) + 1
            for b, c in counts.items():
                matrix[row, b] = (1.0 + math.log(c)) * self.idf[b]
            norm = np.linalg.norm(matrix[row])
            if norm > 0:
                matrix[row] /= norm
        return matrix


class SentenceTransformerEmbedder:
    name = "sentence_transformers"

    def __init__(self, model_name: str):
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError(
                "EMBEDDING_PROVIDER=sentence_transformers requires `pip install sentence-transformers`."
            ) from exc
        self._model = SentenceTransformer(model_name)

    def fit(self, texts: list[str]) -> None:  # pragma: no cover - nothing to fit
        return None

    def embed(self, texts: list[str]) -> np.ndarray:  # pragma: no cover - optional path
        vectors = self._model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)
        return np.asarray(vectors, dtype=np.float32)


def build_embedder(provider: str, model_name: str) -> Embedder:
    if provider == "hashing":
        return HashingTfidfEmbedder()
    if provider == "sentence_transformers":
        return SentenceTransformerEmbedder(model_name)
    raise ValueError(f"Unknown EMBEDDING_PROVIDER: {provider}")


@dataclass
class SearchOutcome:
    results: list[RetrievedChunk] = field(default_factory=list)
    top_score: float = 0.0
    ambiguous: bool = False
    ambiguity_detail: str | None = None
    candidates_below_threshold: int = 0


class VectorIndex:
    def __init__(self, embedder: Embedder):
        self.embedder = embedder
        self._chunks: list[Chunk] = []
        self._matrix: np.ndarray = np.zeros((0, 0), dtype=np.float32)

    def __len__(self) -> int:
        return len(self._chunks)

    def rebuild(self, chunks: list[Chunk]) -> None:
        self._chunks = list(chunks)
        if not self._chunks:
            self._matrix = np.zeros((0, 0), dtype=np.float32)
            return
        texts = [c.text for c in self._chunks]
        self.embedder.fit(texts)
        self._matrix = self.embedder.embed(texts)

    def search(self, query: str, k: int, threshold: float, ambiguity_margin: float) -> SearchOutcome:
        if not self._chunks:
            return SearchOutcome()
        q = self.embedder.embed([query])[0]
        sims = self._matrix @ q
        order = np.argsort(-sims)[: max(k, 1) * 3]  # over-fetch, then apply threshold and cap at k
        outcome = SearchOutcome(top_score=float(sims[order[0]]) if len(order) else 0.0)
        for idx in order:
            score = float(sims[idx])
            if score < threshold:
                outcome.candidates_below_threshold += 1
                continue
            if len(outcome.results) >= k:
                break
            chunk = self._chunks[int(idx)]
            outcome.results.append(
                RetrievedChunk(
                    chunk_id=chunk.chunk_id,
                    doc_id=chunk.doc_id,
                    doc_name=chunk.doc_name,
                    page=chunk.page,
                    score=round(score, 4),
                    text=chunk.text,
                )
            )
        outcome.ambiguous, outcome.ambiguity_detail = _detect_ambiguity(outcome.results, ambiguity_margin)
        return outcome


_VALUE_WITH_UNIT = re.compile(
    r"(\d+(?:\.\d+)?)\s*(days?|weeks?|months?|years?|hours?|mg/dl|mg/g|ml/min|mcg|mg|mmhg|percent|%)(?![a-z])",
    re.I,
)


def _value_units(text: str) -> dict[str, set[str]]:
    """Map each unit to the set of numeric values stated with it, e.g. {'day': {'60'}}."""
    found: dict[str, set[str]] = {}
    for value, unit in _VALUE_WITH_UNIT.findall(text):
        unit = unit.lower().rstrip("s") if unit.lower() in {"days", "weeks", "months", "years", "hours"} else unit.lower()
        found.setdefault(unit, set()).add(value)
    return found


def _detect_ambiguity(results: list[RetrievedChunk], margin: float) -> tuple[bool, str | None]:
    """Flag retrieval ambiguity in two ways, both routed to human review (neither decides which source is right):
      1. Score proximity: the top chunk has a close-scoring competitor from a different document.
      2. Value conflict: two chunks from different documents state different values for the same unit,
         e.g. '60 days' in one policy and '90 days' in another."""
    if len(results) < 2:
        return False, None
    top = results[0]
    for other in results[1:]:
        if other.doc_id != top.doc_id and top.score - other.score <= margin:
            return True, (
                f"'{top.doc_name}' ({top.chunk_id}, score {top.score}) and "
                f"'{other.doc_name}' ({other.chunk_id}, score {other.score}) are within {margin} of each other."
            )
    for i, a in enumerate(results):
        units_a = _value_units(a.text)
        for b in results[i + 1:]:
            if a.doc_id == b.doc_id:
                continue
            units_b = _value_units(b.text)
            for unit in units_a.keys() & units_b.keys():
                if units_a[unit] != units_b[unit]:
                    return True, (
                        f"Conflicting values for '{unit}': '{a.doc_name}' ({a.chunk_id}) states "
                        f"{sorted(units_a[unit])}, '{b.doc_name}' ({b.chunk_id}) states {sorted(units_b[unit])}."
                    )
    return False, None
