"""Offline CPU embedding runtime for the pinned BGE representation."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

from refbound.inputs import InputError, Limits, RefboundError
from refbound.markdown import retrieval_text
from refbound.model_artifacts import EMBEDDING
from refbound.vectors import Representation, validate_embedding

if TYPE_CHECKING:
    from tokenizers import Tokenizer

    from refbound.onnx_text import TextGraph

_CONTEXT = 512
_RUNTIME = {"numpy": "2.5.5", "onnxruntime": "1.32.0", "tokenizers": "0.23.3"}
_CONFIG = {artifact.path: artifact.sha256 for artifact in EMBEDDING.files}
# Serialization contract from 1.2.1. The runtime below reproduces these bytes.
REPRESENTATION = Representation(
    kind="model",
    model=EMBEDDING.name,
    model_revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    artifact=EMBEDDING.repository,
    artifact_revision=EMBEDDING.revision,
    weights_sha256=_CONFIG["model_optimized.onnx"],
    tokenizer_sha256=_CONFIG["tokenizer.json"],
    config_sha256=sha256(
        json.dumps(
            {
                key: value
                for key, value in _CONFIG.items()
                if key not in {"tokenizer.json", "model_optimized.onnx"}
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest(),
    preprocessing=(
        "utf8-strict; CRLF/CR to LF; strip Unicode whitespace; tokenizer right-truncation "
        "512 tokens including special tokens and query prefix; CPU; "
        "fastembed=0.9.1; onnxruntime=1.32.0; tokenizers=0.23.3"
    ),
    query_prefix="Represent this sentence for searching relevant passages: ",
    document_prefix="",
    pooling="CLS (FastEmbed first token, or prepooled export)",
    normalized=True,
    dimensions=384,
    dtype="float32",
    metric="cosine",
)


@dataclass(frozen=True)
class ModelSettings:
    root: Path = Path(".refbound-models")
    batch_size: int = 8
    threads: int = 1

    def __post_init__(self) -> None:
        if type(self.batch_size) is not int or not 1 <= self.batch_size <= 16:
            raise InputError("model.batch_size must be an integer from 1 to 16")
        if type(self.threads) is not int or not 1 <= self.threads <= 4:
            raise InputError("model.threads must be an integer from 1 to 4")

    @property
    def directory(self) -> Path:
        return self.root.resolve() / "embedding"


@dataclass(frozen=True)
class Embedded:
    vector: bytes
    truncated: bool


def configure_offline_runtime() -> None:
    for name, expected in _RUNTIME.items():
        if version(name) != expected:
            raise RefboundError(f"embedding runtime requires locked {name} {expected}")
    # Set before importing the native runtime and keep all inference offline.
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"


class Embedder:
    def __init__(self, settings: ModelSettings) -> None:
        self.settings = settings
        self._model: TextGraph | None = None
        self._tokenizer: Tokenizer | None = None

    def close(self) -> None:
        self._model = None
        self._tokenizer = None

    def _load(self) -> tuple[TextGraph, Tokenizer]:
        configure_offline_runtime()
        from refbound.onnx_text import TextGraph

        try:
            graph = TextGraph(self.settings.directory, EMBEDDING, self.settings.threads)
        except Exception as error:
            raise RefboundError(f"could not load the verified embedding model: {error}") from error
        return graph, graph.raw

    def embed(self, documents: Sequence[bytes], *, query: bool = False) -> list[Embedded]:
        if not 1 <= len(documents) <= self.settings.batch_size or any(
            not isinstance(raw, bytes) or len(raw) > Limits().chunk_bytes for raw in documents
        ):
            raise RefboundError("embedding input exceeds the configured batch or chunk limit")
        if self._model is None or self._tokenizer is None:
            self._model, self._tokenizer = self._load()
        prefix = REPRESENTATION.query_prefix if query else REPRESENTATION.document_prefix
        try:
            texts = [prefix + retrieval_text(raw) for raw in documents]
            counts = [len(row.ids) for row in self._tokenizer.encode_batch(texts)]
            output = []
            for result, count in zip(
                self._model.embed(texts, batch_size=self.settings.batch_size), counts, strict=True
            ):
                if result.shape != (REPRESENTATION.dimensions,) or result.dtype.name != "float32":
                    raise RefboundError("model returned incompatible vector dimensions or dtype")
                data = result.tobytes()
                validate_embedding(REPRESENTATION, data)
                output.append(Embedded(data, count > _CONTEXT))
            if len(output) != len(documents):
                raise RefboundError("model returned an unexpected embedding count")
        except Exception as error:
            raise RefboundError(f"embedding inference failed: {error}") from error
        return output


@contextmanager
def embedding_runtime(settings: ModelSettings) -> Iterator[Embedder]:
    embedder = Embedder(settings)
    try:
        yield embedder
    finally:
        embedder.close()
