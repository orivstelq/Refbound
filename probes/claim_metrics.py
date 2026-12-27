"""Reconstruct development-only coverage from bound drafts and separate AI reviews."""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from claim_critic import COVERAGE, LABELS, Audit, decide
from claim_reader import Draft
from claim_verification import restore_rows

from refbound.application import decode_json

Row = dict[str, Any]
ARMS = ("ceiling", "direct", "prior", "obligations")


def records(work: Path, *names: str) -> dict[str, Row]:
    rows: dict[str, Row] = {}
    for name in names:
        with (work / (name + ".jsonl")).open(encoding="utf-8") as stream:
            for line in stream:
                item = decode_json(line)
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("id"), str)
                    or item["id"] in rows
                ):
                    raise ValueError("malformed or duplicate record")
                rows[item["id"]] = item
    return rows


def outcomes(
    kind: str,
    draft: Draft | None,
    review: Row,
    verification: Row,
    content: Row | None,
    critic: Row | None,
) -> dict[str, str]:
    labels = review["labels"]
    checks = verification["checks"]
    correct = review["correct"]
    n = len(draft.claims) if draft else 0
    if (
        type(correct) is not bool
        or not review["rationale"]
        or not isinstance(labels, list)
        or len(labels) != n
        or len(checks) != n
        or any(
            z not in ("supported", "insufficient", "contradicted", "unresponsive") for z in labels
        )
        or (
            correct
            and (
                draft is None
                or bool(n) != (kind != "none")
                or any(v != "supported" for v in labels)
            )
        )
    ):
        raise ValueError("review does not match proposal")
    state = "error" if draft is None else "verified_inputs" if n else "abstained"
    if verification["state"] != state:
        raise ValueError("inconsistent verifier input")
    raw = (
        ("correct" if correct else "wrong")
        if n
        else ("error" if draft is None else "abstained" if correct else "missed")
    )
    result = {"raw": raw}
    for name in ("selected", "adjacent", "parent", "strict"):
        passed = all(
            (v[name] is True if name == "strict" else v[name] == "entailment") for v in checks
        )
        result[name] = raw if passed else "withheld"
    if content is None or critic is None:
        return result
    if type(content["complete"]) is not bool or not content["rationale"]:
        raise ValueError("missing content review")
    # An oracle may only choose between keeping and removing missing declarations.
    # Neither missing facets nor unsupported claims can be repaired here.
    complete = (
        kind in ("full", "negative")
        and content["complete"]
        and all(z == "supported" for z in labels)
    )
    cleared = ("correct" if complete else "wrong") if n else raw
    result["cleared"] = cleared
    result["oracle"] = "correct" if cleared == "correct" else raw
    for veto, key in ((False, "coverage"), (True, "strict")):
        if "error" in critic:
            value = "error"
        elif draft and draft.claims:
            audit = Audit(tuple(critic["audit"]["labels"]), critic["audit"]["coverage"])
            mode = decide(draft, audit, veto=veto)
            if (
                audit.coverage not in COVERAGE
                or any(z not in LABELS for z in audit.labels)
                or mode != critic[key]
            ):
                raise ValueError("critic replay mismatch")
            value = {"complete": cleared, "partial": raw, "withhold": "withheld"}[mode]
        elif draft and critic.get("abstained") is True:
            value = raw
        else:
            raise ValueError("missing critic decision")
        result["critic_" + key] = value
    return result


def summarize(indexes: Path, work: Path, arm: str, digest: str) -> dict[str, dict[str, int]]:
    subset = arm != "ceiling"
    review = records(work, *(f"{arm}-{j}-review" for j in range(2 if subset else 4)))
    verification = records(work, arm + "-verified")
    content = records(work, "content-0-review", "content-1-review") if not subset else {}
    critics = records(work, "critic") if not subset else {}
    totals: dict[str, Counter[str]] = {}
    rows = restore_rows(indexes, work / (arm + ".jsonl"), digest, subset)
    for case, draft, _ in rows:
        i = case["id"]
        kind = case["kind"]
        scores = outcomes(
            kind,
            draft,
            review.pop(i),
            verification.pop(i),
            None if subset else content.pop(i),
            None if subset else critics.pop(i),
        )
        for method, value in scores.items():
            counter = totals.setdefault(method, Counter())
            counter[value] += 1
            counter["answerable"] += int(kind != "none")
            counter["emitted"] += int(value in {"correct", "wrong"})
            counter["utility"] += int(value == "correct") - 4 * int(value == "wrong")
            if value == "correct":
                counter[kind] += 1
    if review or verification or content or critics:
        raise ValueError("unexpected review rows")
    return {k: dict(v) for k, v in totals.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("indexes", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("arm", choices=ARMS)
    parser.add_argument("digest")
    print(json.dumps(summarize(**vars(parser.parse_args())), sort_keys=True))
