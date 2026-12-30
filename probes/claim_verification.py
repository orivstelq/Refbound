"""Development-only semantic verification of replayed proposals, without labels."""

import argparse
import json
from collections.abc import Callable, Iterator
from dataclasses import asdict
from hashlib import file_digest, sha256
from pathlib import Path
from time import monotonic
from typing import Any

import numpy as np
import onnxruntime as ort
from claim_reader import BASELINE, Draft, Proposal, parse
from evidence_plan import Block, blocks, context
from nli_development import FILES, LABELS
from plan_replay import DEVELOPMENT, restore
from tokenizers import Tokenizer

from refbound.application import decode_json
from refbound.embeddings import configure_offline_runtime
from refbound.signals import heading_context
from refbound.store import Citation

Judge = Callable[[str, str], str]


def replay(saved: object, bank: dict[int, Block]) -> Draft:
    """Match typed JSON values against regenerated blocks, even for numeric offsets."""
    if (
        not isinstance(saved, dict)
        or saved.keys() != {"claims", "missing"}
        or not isinstance(saved["claims"], list)
    ):
        raise ValueError("invalid stored draft")
    reverse = {json.dumps(asdict(b), sort_keys=True): i for i, b in bank.items()}
    claims = []
    for item in saved["claims"]:
        if (
            not isinstance(item, dict)
            or item.keys() != {"text", "support"}
            or not isinstance(item["support"], list)
        ):
            raise ValueError("invalid stored claim")
        ids = [reverse.get(json.dumps(b, sort_keys=True)) for b in item["support"]]
        claims.append(dict(text=item["text"], ids=ids))
    result = parse(dict(claims=claims, missing=saved["missing"]), bank)
    if json.dumps(asdict(result), sort_keys=True) != json.dumps(saved, sort_keys=True):
        raise ValueError("claim replay mismatch")
    return result


def restore_rows(
    indexes: Path, proposals: Path, digest: str, subset: bool
) -> Iterator[tuple[dict[str, Any], Draft | None, tuple[Citation, ...]]]:
    data = (indexes / "study/development.jsonl").read_bytes()
    baseline = (indexes / "baseline.jsonl").read_bytes()
    raw = proposals.read_bytes()
    if (
        sha256(data).hexdigest() != DEVELOPMENT
        or sha256(baseline).hexdigest() != BASELINE
        or sha256(raw).hexdigest() != digest
    ):
        raise ValueError("unexpected development input")
    cases = zip(data.splitlines(), baseline.splitlines(True), strict=True)
    pairs = (p for i, p in enumerate(cases) if not subset or i % 8 in (0, 4, 6, 7))
    for (line, source), row in zip(pairs, raw.splitlines(), strict=True):
        case = json.loads(line)
        pred = decode_json(row.decode())
        if (
            not isinstance(pred, dict)
            or pred["id"] != case["id"]
            or pred["base"] != sha256(source).hexdigest()
            or ("draft" in pred) == ("error" in pred)
        ):
            raise ValueError("development row mismatch")
        parents = restore(indexes, case, json.loads(source))
        _, bank = context(parents)
        if "error" in pred:
            yield case, None, parents
            continue
        if sorted({b.citation for b in bank.values()}) != pred["included"]:
            raise ValueError("changed source set")
        yield case, replay(pred["draft"], bank), parents


def classifier(model: Path) -> Judge:
    for filename, digest in FILES.items():
        with (model / filename).open("rb") as file:
            if file_digest(file, "sha256").hexdigest() != digest:
                raise ValueError(f"unexpected classifier artifact {filename}")
    config = json.loads((model / "config.json").read_bytes())
    if tuple(config["id2label"][str(i)] for i in range(3)) != LABELS:
        raise ValueError("unexpected classifier labels")
    configure_offline_runtime()
    tokenizer = Tokenizer.from_file(str(model / "tokenizer.json"))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(model / "model_qint8_arm64.onnx"), options, providers=["CPUExecutionProvider"]
    )
    names = {node.name for node in session.get_inputs()}

    def predict(premise: str, claim: str) -> str:
        pair = tokenizer.encode(premise, claim)
        if len(pair.ids) > 512:
            return "overlength"
        inputs = {
            "attention_mask": pair.attention_mask,
            "input_ids": pair.ids,
            "token_type_ids": pair.type_ids,
        }
        (scores,) = session.run(
            ["logits"], {k: np.array([inputs[k]], dtype=np.int64) for k in names}
        )
        if (
            scores.shape != (1, 3)
            or not np.isfinite(scores).all()
            or (scores == scores.max()).sum() != 1
        ):
            raise ValueError("invalid or tied classification")
        return LABELS[int(scores.argmax())]

    return predict


def verify(proposal: Proposal, parents: tuple[Citation, ...], predict: Judge) -> dict[str, Any]:
    """Group evidence in source order. Never form a sentence across disjoint ranges."""
    cited = set(proposal.support)
    selected: list[str] = []
    adjacent: list[str] = []
    whole: list[str] = []
    local: list[str] = []
    found: set[Block] = set()
    for parent in parents:
        units = blocks(parent)
        included = {i for i, b in enumerate(units) if b in cited}
        if not included:
            continue
        prefix = heading_context(parent) + "\n\n"
        found.update(units[i] for i in included)
        near = sorted({j for i in included for j in (i - 1, i, i + 1) if 0 <= j < len(units)})
        selected.append(prefix + "\n\n".join(units[i].text for i in sorted(included)))
        adjacent.append(prefix + "\n\n".join(units[i].text for i in near))
        whole.append(prefix + parent.quote)
        local.extend(prefix + units[i].text for i in near)
    if not cited or found != cited:
        raise ValueError("unbound support")
    cache: dict[str, str] = {}

    def run(premises: list[str]) -> str:
        premise = "\n\n".join(premises)
        if premise not in cache:
            cache[premise] = predict(premise, proposal.text)
        return cache[premise]

    votes = {
        k: run(v) for k, v in (("selected", selected), ("adjacent", adjacent), ("parent", whole))
    }
    checks = [run([s]) for s in local]
    strict = votes["selected"] == votes["adjacent"] == "entailment" and all(
        x in {"entailment", "neutral"} for x in checks
    )
    return dict(**votes, local=checks, strict=strict)


def run(
    indexes: Path, proposals: Path, digest: str, model: Path, output: Path, subset: bool
) -> None:
    predict = classifier(model)
    with output.open("x", encoding="utf-8") as file:
        for case, draft, parents in restore_rows(indexes, proposals, digest, subset):
            start = monotonic()
            checks = [verify(c, parents, predict) for c in draft.claims] if draft else []
            state = "error" if draft is None else "verified_inputs" if checks else "abstained"
            result = dict(id=case["id"], state=state, checks=checks, seconds=monotonic() - start)
            print(json.dumps(result), file=file, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("indexes", "proposals", "model", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("digest")
    parser.add_argument("--subset", action="store_true")
    run(**vars(parser.parse_args()))
