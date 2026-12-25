"""Measure entailment on exposed negative examples with hand-written hypotheses."""

import argparse
import json
import resource
from hashlib import file_digest, sha256
from pathlib import Path
from time import monotonic
from typing import Any

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from refbound.embeddings import configure_offline_runtime

FILES = {
    "config.json": "885d0dceae8fa5c136da9209121ec9eb11160488e840de3bc1f29353674e5712",
    "tokenizer.json": "5124ef2ead1a10a717703bc436de7f353da76d6340e4587719b42b1693707964",
    "model_qint8_arm64.onnx": "a1da6815c8da542d16381c7d84892d409b4b6604d655bb3054ecb15dd8714e6e",
}
MANIFEST = "d08e4a6090684baf28240d42b5b88e84c1ceee598b08a2ad104cf2318832873d"
HYPOTHESES = {
    "exception-control-flow": (
        "A path operation continues after a helper raises HTTPException.",
        "Raising HTTPException in a helper interrupts the path operation.",
        "The HTTPException response is logged by the helper.",
    ),
    "exclusive-field-defaults": (
        "A Field can be given both default and default_factory.",
        "A Field cannot be given both default and default_factory.",
        "The Field's default_factory can take a keyword argument.",
    ),
    "http-status-vs-json": (
        "Successfully calling r.json() proves the HTTP request succeeded.",
        "Calling r.json() may succeed even if the response was unsuccessful.",
        "An unsuccessful HTTP response is cached by Requests.",
    ),
    "unexpected-pass-default": (
        "XPASS fails the pytest suite by default.",
        "XPASS does not fail the pytest suite by default.",
        "XPASS appears in pytest's JUnit XML output.",
    ),
    "lazy-query-construction": (
        "Calling QuerySet.exclude() immediately executes a database query.",
        "QuerySet.exclude() builds a query without executing it immediately.",
        "QuerySet.exclude() makes a copy of an existing query.",
    ),
    "implicit-insert-commit": (
        "Executing a Core INSERT on a connection in SQLAlchemy 2.0 commits it implicitly.",
        "In SQLAlchemy 2.0, executing a Core INSERT on a connection does not autocommit.",
        "A Core INSERT creates a savepoint in an existing transaction.",
    ),
    "unequal-axis-broadcast": (
        "Two corresponding axes of lengths 2 and 3 can broadcast together.",
        "Two corresponding axes of lengths 2 and 3 cannot broadcast together.",
        "The type of a broadcast result depends on the input dtypes.",
    ),
    "label-slice-endpoints": (
        "A pandas .loc label slice excludes the stop label when that label exists.",
        "A pandas .loc label slice includes the stop label when that label exists.",
        "The stop endpoint can be a callable.",
    ),
}
LABELS = ("contradiction", "entailment", "neutral")


def run(model: Path, cases: list[dict[str, Any]], gold: dict[str, str]) -> None:
    started = monotonic()
    for filename, digest in FILES.items():
        with (model / filename).open("rb") as file:
            if file_digest(file, "sha256").hexdigest() != digest:
                raise ValueError(f"unexpected artifact bytes: {filename}")
    config = json.loads((model / "config.json").read_bytes())
    if tuple(config["id2label"][str(i)] for i in range(3)) != LABELS:
        raise ValueError("unexpected classifier label order")
    configure_offline_runtime()
    tokenizer = Tokenizer.from_file(str(model / "tokenizer.json"))
    pad = tokenizer.token_to_id("[PAD]")
    if pad is None:
        raise ValueError("no padding token")
    tokenizer.enable_padding(pad_id=pad)
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(model / "model_qint8_arm64.onnx"), options, providers=["CPUExecutionProvider"]
    )
    inputs = {node.name for node in session.get_inputs()}
    print(json.dumps({"setup_seconds": monotonic() - started}), flush=True)
    for case in cases:
        if case["kind"] != "negative":
            continue
        hypotheses = HYPOTHESES[case["group"]]
        for source, premise in (
            ("anchor", case["anchor"]["quote"]),
            ("indexed_occurrence", gold[case["id"]]),
        ):
            batch = tokenizer.encode_batch([(premise, h) for h in hypotheses])
            if any(len(item.ids) > 512 for item in batch):
                print(json.dumps({"case": case["id"], "source": source, "error": "too_long"}))
                continue
            tensors = {
                "attention_mask": np.array([p.attention_mask for p in batch], dtype=np.int64),
                "input_ids": np.array([p.ids for p in batch], dtype=np.int64),
                "token_type_ids": np.array([p.type_ids for p in batch], dtype=np.int64),
            }
            started = monotonic()
            (logits,) = session.run(["logits"], {k: tensors[k] for k in inputs})
            if logits.shape != (3, 3) or not np.isfinite(logits).all():
                raise ValueError("unexpected classifier scores")
            scores = np.exp(logits - logits.max(axis=1, keepdims=True))
            scores /= scores.sum(axis=1, keepdims=True)
            elapsed = monotonic() - started
            print(
                json.dumps(
                    {
                        "case": case["id"],
                        "source": source,
                        "seconds": elapsed,
                        "pairs": [
                            {
                                "expected": label,
                                "hypothesis": hypothesis,
                                "probabilities": dict(
                                    zip(LABELS, probabilities.tolist(), strict=True)
                                ),
                            }
                            for label, hypothesis, probabilities in zip(
                                LABELS, hypotheses, scores, strict=True
                            )
                        ],
                    }
                ),
                flush=True,
            )
    print(json.dumps({"parent_maxrss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    raw = args.manifest.read_bytes()
    if sha256(raw).hexdigest() != MANIFEST:
        parser.error("only the exposed v1.1-eval-1 development manifest is supported")
    with args.trace.open(encoding="utf-8") as stream:
        gold = {
            row["case"]: min((item["occurrences"][0]["quote"] for item in row["gold"]), key=len)
            for line in stream
            if (row := json.loads(line)).get("gold")
        }
    run(args.model, json.loads(raw)["cases"], gold)


if __name__ == "__main__":
    main()
