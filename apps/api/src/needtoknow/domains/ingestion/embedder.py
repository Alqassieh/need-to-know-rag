"""Text embedders. Tests and CI use FakeEmbedder and never download a model."""

import hashlib
import math
import struct
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from needtoknow.config import Settings
from needtoknow.db.models import EMBEDDING_DIM

if TYPE_CHECKING:
    from fastembed import TextEmbedding


class Embedder(Protocol):
    @property
    def dim(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]:
        """Embed a search query (some models use a different input form for queries)."""
        ...


class FakeEmbedder:
    """Deterministic unit vectors derived from SHA-256 of the text. Not semantic."""

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self._dim = dim

    @property
    def dim(self) -> int:
        return self._dim

    def _vector(self, text: str) -> list[float]:
        raw = hashlib.shake_256(text.encode("utf-8")).digest(4 * self._dim)
        ints = struct.unpack(f"<{self._dim}i", raw)
        vec = [i / 2**31 for i in ints]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        # Same function as for documents: a query equal to a chunk's text scores 1.0.
        return self._vector(text)


class FastEmbedder:
    """fastembed (ONNX). The model is downloaded to cache_dir on first use."""

    def __init__(self, model_name: str, cache_dir: Path, dim: int = EMBEDDING_DIM) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._dim = dim
        self._model: TextEmbedding | None = None

    @property
    def dim(self) -> int:
        return self._dim

    def _load(self) -> "TextEmbedding":
        if self._model is None:
            # Imported here: importing fastembed loads onnxruntime, which the API never needs.
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self._model_name, cache_dir=str(self._cache_dir))
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = [v.tolist() for v in self._load().embed(list(texts))]
        if vectors and len(vectors[0]) != self._dim:
            raise RuntimeError(
                f"{self._model_name} returned {len(vectors[0])} dims; expected {self._dim}"
            )
        return vectors

    def embed_query(self, text: str) -> list[float]:
        # fastembed's model-specific query path. For bge-small-en-v1.5 it adds no instruction
        # (v1.5 does not need one), but other models may.
        (vector,) = list(self._load().query_embed(text))
        return [float(x) for x in vector]


def make_embedder(settings: Settings) -> Embedder:
    if settings.embedder == "fake":
        return FakeEmbedder()
    return FastEmbedder(settings.embedding_model, settings.model_cache_dir)
