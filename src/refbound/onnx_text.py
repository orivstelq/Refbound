"""CPU-only execution for the verified BERT exports. Imported only on first use."""

import json
from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np
import onnxruntime as ort
from numpy.typing import NDArray
from tokenizers import AddedToken, Encoding, Tokenizer

from refbound.inputs import RefboundError
from refbound.model_artifacts import EMBEDDING, MINILM, RERANKER, Model, verify_model

_CPU = "CPUExecutionProvider"
_FIELDS = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}


class TextGraph:
    def __init__(self, directory: Path, model: Model, threads: int) -> None:
        if model not in (EMBEDDING, MINILM, RERANKER) or not 1 <= threads <= 4:
            raise RefboundError("unsupported text graph or thread count")
        verify_model(model, directory)
        conf = json.loads((directory / "tokenizer_config.json").read_bytes())
        specials = json.loads((directory / "special_tokens_map.json").read_bytes())
        tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        tokenizer.add_special_tokens(
            [AddedToken(**s, special=True) if isinstance(s, dict) else s for s in specials.values()]
        )
        pad = conf["pad_token"]
        pad_id = tokenizer.token_to_id(pad)
        if conf["model_max_length"] != 512 or pad_id is None:
            raise RefboundError("incompatible text tokenizer")
        # Independent lengths must not include padding or lose truncated tokens.
        self.raw = Tokenizer.from_str(tokenizer.to_str())
        self.raw.no_padding()
        self.raw.no_truncation()
        if model != EMBEDDING:
            # Pair diagnostics compare sequence lengths without batch padding.
            self.raw.enable_truncation(512, direction="right", strategy="longest_first")
        tokenizer.enable_truncation(512, direction="right", strategy="longest_first")
        tokenizer.enable_padding(pad_id=pad_id, pad_token=pad, direction="right")
        self.tokenizer = tokenizer
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = threads
        filename = next(a.path for a in model.files if a.path.endswith(".onnx"))
        if _CPU not in ort.get_available_providers():
            raise RefboundError("CPUExecutionProvider unavailable")
        session = ort.InferenceSession(str(directory / filename), options, providers=[_CPU])
        inputs = session.get_inputs()
        self.fields = {x.name for x in inputs}
        expected = "last_hidden_state" if model == EMBEDDING else "logits"
        output = session.get_outputs()[0]
        if (
            session.get_providers() != [_CPU]
            or self.fields != set(_FIELDS)
            or any(x.type != "tensor(int64)" or len(x.shape) != 2 for x in inputs)
            or output.name != expected
            or output.type != "tensor(float)"
        ):
            raise RefboundError("unexpected text graph contract")
        self.session = session
        self.output = expected

    def _run(self, rows: list[Encoding]) -> NDArray[np.float32]:
        feeds = {
            name: np.asarray([getattr(x, attr) for x in rows], dtype=np.int64)
            for name, attr in _FIELDS.items()
        }
        out: NDArray[np.float32] = self.session.run([self.output], feeds)[0]
        expected = (
            (*feeds["input_ids"].shape, 384)
            if self.output == "last_hidden_state"
            else (len(rows), 1)
        )
        if out.shape != expected or out.dtype != np.float32 or not np.isfinite(out).all():
            raise RefboundError("invalid text graph output")
        return out

    def embed(self, texts: list[str], *, batch_size: int) -> Iterator[NDArray[np.float32]]:
        if self.output != "last_hidden_state" or not 1 <= len(texts) <= batch_size <= 16:
            raise RefboundError("invalid embedding batch")
        vectors = self._run(self.tokenizer.encode_batch(texts))[:, 0, :]
        norms = np.linalg.norm(vectors, ord=2, axis=1, keepdims=True)
        yield from vectors / np.maximum(norms, 1e-12)

    def rerank(self, question: str, passages: Sequence[str], *, batch_size: int) -> Iterator[float]:
        if self.output != "logits" or not 1 <= len(passages) <= batch_size <= 8:
            raise RefboundError("invalid reranking batch")
        pairs = self.tokenizer.encode_batch([(question, p) for p in passages])
        yield from map(float, self._run(pairs)[:, 0])
