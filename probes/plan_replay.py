"""Audit an exposed development trace and a same-pool evidence planner run."""

import argparse
import json
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any

from evaluation_metrics import SnapshotIdentity
from evidence_plan import Block, bind, context

from refbound.signals import facets
from refbound.store import Citation, CitationReference, verify_citation

DEVELOPMENT = "b553307139e9cd9e2551f8cd36e169cf9ec17e13610443c191f9e023f82b497c"


def restore(indexes: Path, case: dict[str, Any], baseline: dict[str, Any]) -> tuple[Citation, ...]:
    """An alternate passage is eligible only if it belongs to this same exact snapshot."""
    keys = ("package", "version", "commit")
    if any(case[k] != baseline[k] for k in (*keys, "question", "id")):
        raise ValueError("request mismatch")
    result = baseline["result"]
    scope = SnapshotIdentity(
        case["package"], case["version"], result["scope"]["repository"], case["commit"]
    )
    if not scope.matches(result["scope"]):
        raise ValueError("retrieval scope mismatch")
    database = indexes / (case["package"] + ".sqlite3")
    parents = []
    for row in result["diagnostic_candidates"]:
        raw = row["occurrences"][0]
        if not scope.matches(raw["reference"]):
            raise ValueError("candidate mismatch")
        parents.append(
            verify_citation(
                database,
                case["package"],
                case["version"],
                CitationReference(**raw["reference"]),
                raw["quote"],
            )
        )
    return tuple(parents)


def replay_plan(
    question: str, bank: dict[int, Block], saved: list[dict[str, Any]]
) -> tuple[Block, ...]:
    # The saved data is untrusted. Recover block IDs only by equality with
    # regenerated text, absolute UTF-8 boundaries and the parent citation ID.
    reverse = {block: i for i, block in bank.items()}
    plan = []
    for row in saved:
        try:
            ids = [reverse[Block(**block)] for block in row["support"]]
        except (KeyError, TypeError) as exc:
            raise ValueError("unknown evidence block") from exc
        plan.append({"relation": row["relation"], "ids": ids})
    decisions = bind(facets(question), bank, {"plan": plan})
    if [
        asdict(decision) | {"support": [asdict(b) for b in decision.support]}
        for decision in decisions
    ] != saved:
        raise ValueError("decision differs from source plan")
    return tuple(b for decision in decisions for b in decision.support)


def contains(spans: list[dict[str, Any]], parents: tuple[Citation, ...]) -> bool:
    return bool(spans) and all(
        any(
            c.source_path == s["path"]
            and c.source_sha256 == s["sha256"]
            and c.start_byte <= s["start"] < s["end"] <= c.end_byte
            for c in parents
        )
        for s in spans
    )


def audit(manifest: Path, indexes: Path, baseline: Path, plans: Path) -> Counter[str]:
    data = manifest.read_bytes()
    if sha256(data).hexdigest() != DEVELOPMENT:
        raise ValueError("expected the separate ten-library development manifest")
    totals: Counter[str] = Counter()
    with baseline.open("rb") as original, plans.open("rb") as proposed:
        for raw, line, output in zip(data.splitlines(), original, proposed, strict=True):
            case, current, attempt = json.loads(raw), json.loads(line), json.loads(output)
            if case["id"] != attempt["id"] or sha256(line).hexdigest() != attempt["base"]:
                raise ValueError("development input mismatch")
            parents = restore(indexes, case, current)
            _, bank = context(parents)
            visible = {b.citation for b in bank.values()}
            totals["requests"] += 1
            totals["parents"] += len(parents)
            totals["anchor_at_five"] += contains(case["spans"], parents[:5])
            totals["anchor_in_pool"] += contains(case["spans"], parents)
            totals["anchor_in_context"] += contains(
                case["spans"],
                tuple(c for c in parents if c.reference and c.reference.reference_id in visible),
            )
            if "error" in attempt:
                if "plan" in attempt:
                    raise ValueError("ambiguous failure record")
                totals["errors"] += 1
                continue
            if sorted(visible) != attempt["included"] or len(bank) != attempt["blocks"]:
                raise ValueError("changed planner context")
            support = replay_plan(case["question"], bank, attempt["plan"])
            totals["blocks"] += len(support)
            totals["emitted"] += bool(support)
            totals["multi_parent"] += len({b.citation for b in support}) > 1
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "indexes", "baseline", "plans"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.manifest, args.indexes, args.baseline, args.plans), sort_keys=True))
