"""Offline graph-boundary checks without fetching model artifacts."""

from types import SimpleNamespace

import numpy as np
import pytest
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from tokenizers.processors import BertProcessing

from refbound.inputs import RefboundError
from refbound.onnx_text import TextGraph


def graph(name: str, output: object) -> TextGraph:
    model = TextGraph.__new__(TextGraph)
    model.output = name
    t = Tokenizer(WordLevel({"[UNK]": 0, "[CLS]": 1, "[SEP]": 2, "é": 3}, unk_token="[UNK]"))
    t.pre_tokenizer = Whitespace()
    t.post_processor = BertProcessing(("[SEP]", 2), ("[CLS]", 1))
    t.enable_truncation(512)
    t.enable_padding()
    model.tokenizer = t

    def run(names: list[str], feeds: dict[str, object]) -> list[object]:
        assert names == [name]
        assert set(feeds) == {"input_ids", "attention_mask", "token_type_ids"}
        assert all(isinstance(v, np.ndarray) and v.dtype == np.int64 for v in feeds.values())
        return [output]

    model.session = SimpleNamespace(run=run)
    return model


def test_cls_normalization_and_padding() -> None:
    arr = np.zeros((3, 512, 384), dtype=np.float32)
    arr[:, 0, 0] = 2
    arr[:, 1, 1] = 90
    model = graph("last_hidden_state", arr)
    vectors = list(model.embed(["", "  \t ", "é " * 513], batch_size=3))
    assert len(vectors) == 3 and all(x[0] == 1 and x.sum() == 1 for x in vectors)


def test_pair_logits_preserve_ties_and_direction() -> None:
    model = graph("logits", np.array([[1], [1], [-3]], dtype=np.float32))
    assert list(model.rerank("é", ["one", "one", "two"], batch_size=3)) == [1.0, 1.0, -3.0]


@pytest.mark.parametrize(
    "bad",
    [np.ones((1, 2), dtype=np.float32), np.ones((1, 1)), np.array([[np.nan]], dtype=np.float32)],
)
def test_bad_logit_contract(bad: object) -> None:
    with pytest.raises(RefboundError, match="graph output"):
        list(graph("logits", bad).rerank("which", ["one"], batch_size=1))
