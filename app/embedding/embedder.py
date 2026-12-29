"""Turns text into vectors with a SentenceTransformers model that runs on this machine.

A vector is a list of numbers that stands for the meaning of a text. Two texts about the same thing
get vectors that point the same way, which is what the search step compares.
"""

import hashlib
import re
import threading
from functools import lru_cache

from app import config as C

_FAKE_DIMENSION = 64
_model = None
_lock = threading.Lock()  # the model is loaded once and used by one thread at a time


def _load():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer  # slow import, so only when needed

        _model = SentenceTransformer(C.EMBED_MODEL, device="cpu")
    return _model


def _fake(text: str) -> list[float]:
    """Offline stand-in for tests: count words into buckets. Similar words give similar vectors."""
    vector = [0.0] * _FAKE_DIMENSION
    for word in re.findall(r"[a-z0-9]{3,}", text.lower()):
        vector[int(hashlib.sha256(word.encode()).hexdigest(), 16) % _FAKE_DIMENSION] += 1.0
    norm = sum(x * x for x in vector) ** 0.5 or 1.0
    return [x / norm for x in vector]


def _encode(batch: list[str]) -> list[list[float]]:
    if C.FAKE_MODELS:
        return [_fake(text) for text in batch]
    with _lock:
        # normalize_embeddings scales every vector to length 1, so a dot product of two vectors
        # is their cosine similarity
        return _load().encode(batch, normalize_embeddings=True, show_progress_bar=False).tolist()


def dimension() -> int:
    """How many numbers one vector has. The search index must be created with the same size."""
    if C.FAKE_MODELS:
        return _FAKE_DIMENSION
    with _lock:
        return _load().get_embedding_dimension()


def embed_documents(texts: list[str]) -> list[list[float]]:
    """One vector per text, computed EMBED_BATCH_SIZE texts at a time.

    Batches are faster than one text per call, and a fixed size keeps memory use flat however large
    the document is.
    """
    vectors: list[list[float]] = []
    for start in range(0, len(texts), C.EMBED_BATCH_SIZE):
        vectors += _encode(texts[start : start + C.EMBED_BATCH_SIZE])
    return vectors


@lru_cache(maxsize=1024)
def embed_query(text: str) -> list[float]:
    """The vector for a question. Cached, because the same questions come back often."""
    return _encode([C.EMBED_QUERY_PREFIX + text])[0]
