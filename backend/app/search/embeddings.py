"""Text embeddings for semantic search.

Default: BAAI/bge-small-en-v1.5 through fastembed (ONNX, CPU, 384 dimensions, no GPU or PyTorch needed).
Fallback: a feature-hashing embedder, used by the tests and whenever the model cannot load.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading

import numpy as np

from ..config import get_settings

log = logging.getLogger(__name__)
DIM = 384
_lock = threading.Lock()
_model = None
_provider: str | None = None


class HashEmbedder:
    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            words = re.findall(r"[a-z0-9]+", t.lower())
            feats = words + [f"{a}_{b}" for a, b in zip(words, words[1:])]
            for w in words:
                feats += [w[k:k + 3] for k in range(max(len(w) - 2, 1))]
            for f in feats:
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
                out[i, h % DIM] += 1.0 if (h >> 63) & 1 else -1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


class FastEmbedder:
    def __init__(self, name: str):
        from fastembed import TextEmbedding

        self.model = TextEmbedding(name)

    def embed(self, texts: list[str]) -> np.ndarray:
        vecs = np.array(list(self.model.embed(texts, batch_size=64)), dtype=np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        return vecs / np.where(norms == 0, 1, norms)


def get_embedder():
    global _model, _provider
    s = get_settings()
    with _lock:
        if _model is not None and _provider == s.embedding_provider:
            return _model
        _provider = s.embedding_provider
        if s.embedding_provider == "fastembed":
            try:
                _model = FastEmbedder(s.embedding_model)
                return _model
            except Exception as exc:  # pragma: no cover - depends on model download
                log.warning("fastembed unavailable (%s); falling back to hashing embedder", exc)
        _model = HashEmbedder()
        return _model


def embed(texts: list[str]) -> np.ndarray:
    if not texts:
        return np.zeros((0, DIM), dtype=np.float32)
    return get_embedder().embed(texts)
