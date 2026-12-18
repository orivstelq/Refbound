"""Bounded, offline cross-encoder scoring of verified question-passage pairs."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import TYPE_CHECKING

from refbound.embeddings import configure_offline_runtime
from refbound.inputs import InputError, RefboundError
from refbound.model_artifacts import MINILM, RERANKER, Model, verify_model

if TYPE_CHECKING:
    from fastembed.rerank.cross_encoder import TextCrossEncoder
    from tokenizers import Tokenizer

MAX_RERANK = 20
MAX_QUESTION_BYTES = 4096
MAX_PASSAGE_BYTES = 65536 + 6 * (128 * 4 + 1) + 32
_CONTEXT = 512
_PROVIDER = "CPUExecutionProvider"


# Include scoring input format, tokenization, runtime versions and exact artifact bytes.
def reranker_fingerprint(model: Model) -> str:
    return sha256(
        json.dumps(
            {
                "artifact": asdict(model),
                "feature": "question/verbatim-quote; LF heading prefix first 128 chars per heading",
                "tokens": "BERT pair with special tokens; 512; longest-first right truncation",
                "output": "scalar logits",
                "runtime": "fastembed=0.9.1; onnxruntime=1.32.0; tokenizers=0.23.3; CPU",
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


RERANKER_FINGERPRINT = reranker_fingerprint(RERANKER)


@dataclass(frozen=True)
class RerankSettings:
    candidate_limit: int = MAX_RERANK
    batch_size: int = 4
    threads: int = 1
    time_budget_seconds: int = 15
    profile: str = "m3-v1"

    @property
    def manifest(self) -> Model:
        return MINILM if self.profile == "minilm-v1" else RERANKER

    @property
    def directory(self) -> str:
        return "reranker" if self.profile == "m3-v1" else self.profile

    def __post_init__(self) -> None:
        if self.profile not in ("m3-v1", "minilm-v1"):
            raise InputError("reranker.profile must be m3-v1 or minilm-v1")
        for name, upper in (
            ("candidate_limit", MAX_RERANK),
            ("batch_size", 8),
            ("threads", 4),
            ("time_budget_seconds", 60),
        ):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= upper:
                raise InputError(f"reranker.{name} must be an integer from 1 to {upper}")


@dataclass(frozen=True)
class Relevance:
    score: float
    query_truncated: bool
    passage_truncated: bool


Score = Callable[[str, Sequence[str]], list[Relevance]]


class Reranker:
    def __init__(self, root: Path, settings: RerankSettings) -> None:
        self.directory = root.resolve() / settings.directory
        self.settings = settings
        self._model: TextCrossEncoder | None = None
        self._tokenizer: Tokenizer | None = None
        self._cache: TemporaryDirectory[str] | None = None

    def close(self) -> None:
        self._model = None
        self._tokenizer = None
        if self._cache is not None:
            self._cache.cleanup()
            self._cache = None

    def _load(self) -> tuple[TextCrossEncoder, Tokenizer]:
        manifest = self.settings.manifest
        verify_model(manifest, self.directory)
        configure_offline_runtime()

        import onnxruntime
        from fastembed.common.model_description import ModelSource
        from fastembed.common.preprocessor_utils import load_tokenizer
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        if _PROVIDER not in onnxruntime.get_available_providers():
            raise RefboundError(f"ONNX Runtime provider unavailable: {_PROVIDER}")
        self._cache = TemporaryDirectory(prefix="refbound-reranker-")
        try:
            tokenizer, _ = load_tokenizer(self.directory)
            limits = tokenizer.truncation or {}
            if (limits.get("max_length"), limits.get("direction"), limits.get("strategy")) != (
                _CONTEXT,
                "right",
                "longest_first",
            ):
                raise RefboundError("reranker tokenizer has an incompatible pair truncation policy")
            tokenizer.no_padding()
            if manifest == MINILM and not any(
                item["model"] == manifest.name for item in TextCrossEncoder.list_supported_models()
            ):
                TextCrossEncoder.add_custom_model(
                    manifest.name, ModelSource(hf=manifest.repository), license="apache-2.0"
                )
            model = TextCrossEncoder(
                manifest.name,
                cache_dir=self._cache.name,
                threads=self.settings.threads,
                providers=[_PROVIDER],
                specific_model_path=str(self.directory),
                local_files_only=True,
            )
        except Exception as error:
            self.close()
            raise RefboundError(f"could not load the pinned reranker: {error}") from error
        return model, tokenizer

    def score(
        self,
        question: str,
        passages: Sequence[str],
        *,
        checkpoint: Callable[[], None] | None = None,
    ) -> list[Relevance]:
        if (
            not 1 <= len(passages) <= self.settings.candidate_limit
            or not 1 <= len(question.encode("utf-8")) <= MAX_QUESTION_BYTES
            or any(len(passage.encode("utf-8")) > MAX_PASSAGE_BYTES for passage in passages)
        ):
            raise RefboundError("reranker input exceeds the candidate or pair byte budget")
        deadline = monotonic() + self.settings.time_budget_seconds
        try:
            if self._model is None or self._tokenizer is None:
                self._model, self._tokenizer = self._load()
            tokenizer, model = self._tokenizer, self._model
            query_count = len(tokenizer.encode(question, add_special_tokens=False).ids)
            result = []
            for start in range(0, len(passages), self.settings.batch_size):
                _check_deadline(deadline)
                if checkpoint is not None:
                    checkpoint()
                batch = list(passages[start : start + self.settings.batch_size])
                pairs = tokenizer.encode_batch([(question, passage) for passage in batch])
                passages_only = tokenizer.encode_batch(batch, add_special_tokens=False)
                scores = list(
                    islice(model.rerank(question, batch, batch_size=len(batch)), len(batch) + 1)
                )
                _check_deadline(deadline)
                if checkpoint is not None:
                    checkpoint()
                if len(scores) != len(batch) or any(
                    type(score) not in {int, float} or not math.isfinite(score) for score in scores
                ):
                    raise RefboundError("reranker returned an invalid score or score count")
                for score, pair, original in zip(scores, pairs, passages_only, strict=True):
                    # Standalone lengths can saturate at 512, above the pair's
                    # maximum of 509 content tokens. Comparing counts still detects loss.
                    query_used = pair.sequence_ids.count(0)
                    passage_used = pair.sequence_ids.count(1)
                    result.append(
                        Relevance(score, query_used < query_count, passage_used < len(original.ids))
                    )
            return result
        except Exception as error:
            raise RefboundError(
                f"reranker failed: {error}; check pinned artifacts or reranker limits"
            ) from error


def _check_deadline(deadline: float) -> None:
    if monotonic() >= deadline:
        raise RefboundError("reranker exceeded its time budget")


@contextmanager
def reranking_runtime(root: Path, settings: RerankSettings) -> Iterator[Reranker]:
    runtime = Reranker(root, settings)
    try:
        yield runtime
    finally:
        runtime.close()
