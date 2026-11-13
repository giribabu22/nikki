"""Fuzzy recall vectors (P4.5 of docs/NIKKI_INTELLIGENCE_PLAN.md).

A small offline embedder: words and character trigrams hashed into a fixed
vector and L2-normalised, so "planner", "planning" and a typo like "plannr"
land close together with no model download. This is lexical, not semantic --
it will not know "car" is near "vehicle". `set_embedder` swaps in a real
model (any callable text -> 1-D numpy array) without touching recall.

Opt-in with NIKKI_EMBED_RECALL=true; off, recall is unchanged.
"""
from __future__ import annotations

import os
import re
import zlib
from collections.abc import Callable

import numpy as np

DIM = 512
_WORD_RE = re.compile(r"[a-z0-9']+")

_custom: Callable[[str], np.ndarray] | None = None
_custom_floor: float | None = None
HASHED_FLOOR = 0.3  # cosine a near-miss needs with the offline matcher


def enabled() -> bool:
    return os.getenv("NIKKI_EMBED_RECALL", "false").strip().lower() == "true"


def set_embedder(fn: Callable[[str], np.ndarray] | None, floor: float | None = None) -> None:
    """Swap in a real model. `floor` is the similarity a near-miss needs to be
    admitted to recall (models and the hashed matcher score on different scales)."""
    global _custom, _custom_floor
    _custom, _custom_floor = fn, floor


def floor() -> float:
    return _custom_floor if (_custom is not None and _custom_floor is not None) else HASHED_FLOOR


def _hash(token: str) -> int:
    return zlib.crc32(token.encode("utf-8"))


def embed(text: str) -> np.ndarray:
    if _custom is not None:
        vec = np.asarray(_custom(text), dtype=float)
    else:
        vec = np.zeros(DIM)
        for word in _WORD_RE.findall(text.lower()):
            vec[_hash("w:" + word) % DIM] += 2.0
            padded = f"^{word}$"
            for i in range(len(padded) - 2):
                vec[_hash(padded[i:i + 3]) % DIM] += 1.0
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm else vec


def relevance(query: str, text: str) -> float:
    """How well `text` answers `query`: for each query word, its closest
    word in the text, averaged -- so a one-word query finds a long fact. A
    plugged-in model compares the whole texts instead."""
    if _custom is not None:
        return similarity(query, text)
    q_words, t_words = set(_WORD_RE.findall(query.lower())), set(_WORD_RE.findall(text.lower()))
    if not q_words or not t_words:
        return 0.0
    t_vecs = [embed(w) for w in t_words]
    return sum(max(float(np.dot(embed(q), t)) for t in t_vecs) for q in q_words) / len(q_words)


def similarity(a: str, b: str) -> float:
    """Cosine similarity of the two texts, 0..1."""
    return float(np.dot(embed(a), embed(b)))
