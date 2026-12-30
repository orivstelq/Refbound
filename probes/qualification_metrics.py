"""Frozen semantic decision checks, exact replay and paired intent bootstrap."""

import math
import random
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from v110_eval import rank_metrics, snapshot_identity

from refbound.application import citation_input, verify_index
from refbound.inputs import RefboundError

ANSWERABLE = {"full", "negative", "partial"}


def wilson(n: int, total: int) -> tuple[float, float] | None:
    if not total:
        return None
    z = 1.959963984540054
    p = n / total
    center = p + z * z / (2 * total)
    radius = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total)
    return (
        max(0, (center - radius) / (1 + z * z / total)),
        min(1, (center + radius) / (1 + z * z / total)),
    )


@dataclass(frozen=True)
class Pair:
    label: str
    group: str
    package: str
    kind: str
    local: bool
    remote: bool


def comparison(rows: list[Pair], pins: set[tuple[str, str]]) -> dict[str, Any]:
    counts = Counter(r.package for r in rows)
    versions = Counter(package for package, _ in pins)
    if len({r.label for r in rows}) != len(rows) or any(
        r.kind not in ANSWERABLE
        or not r.group
        or type(r.local) is not bool
        or type(r.remote) is not bool
        for r in rows
    ):
        raise ValueError("invalid paired outcome")
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for row in rows:
        groups[row.package, row.group].append(int(row.local) - int(row.remote))
    if (
        len(rows) < 60
        or len(counts) < 6
        or sum(versions[k] >= 2 for k in counts) < 4
        or len(groups) < 30
        or max(counts.values()) * 4 > len(rows)
        or sum(r.kind == "negative" for r in rows) < 12
        or sum(r.kind == "partial" for r in rows) < 10
    ):
        raise ValueError("insufficient comparable population")
    rng = random.Random(110)
    population = [(sum(groups[k]), len(groups[k])) for k in sorted(groups)]
    samples = []
    for _ in range(20_000):
        # Draw whole paired groups. Divide by requests, not groups, in each draw.
        sample = rng.choices(population, k=len(population))
        samples.append(sum(x for x, _ in sample) / sum(n for _, n in sample))
    lower = sorted(samples)[999]
    a, b = sum(r.local for r in rows), sum(r.remote for r in rows)
    return dict(
        local=a,
        remote=b,
        total=len(rows),
        groups=len(groups),
        delta=(a - b) / len(rows),
        lower=lower,
        passed=lower > -0.10 and a / len(rows) >= 0.70,
    )


def semantic_credit(
    kind: str,
    verdict: str,
    *,
    emitted: bool,
    replayed: bool,
    entailed: bool,
    responsive: bool,
    complete: bool,
    missing_identified: bool,
) -> bool:
    """The four semantic flags are external source judgments, never inferred from replay."""
    if not replayed:
        return False
    if kind in ("none", "unavailable"):
        return not emitted and verdict == (
            "INSUFFICIENT_EVIDENCE" if kind == "none" else "VERSION_UNAVAILABLE"
        )
    if kind not in ANSWERABLE or not emitted or not (entailed and responsive and complete):
        return False
    if kind == "partial":
        return verdict == "PARTIAL_EVIDENCE" and missing_identified
    return verdict == "SUFFICIENT_EVIDENCE"


def replay(
    db: Path, case: dict[str, Any], result: dict[str, Any], groups: Iterable[list[dict[str, Any]]]
) -> dict[str, Any]:
    scope = result["scope"]
    expected = (
        snapshot_identity(case["package"], case["version"], case["commit"])
        if case["commit"]
        else None
    )
    ok = (
        (scope is not None and expected.matches(scope))
        if expected
        else scope is None and result["verdict"] == "VERSION_UNAVAILABLE"
    )
    total = errors = wrong = 0
    ranking = []
    for group in groups:
        refs = []
        for item in group:
            total += 1
            raw = item["reference"]
            if not expected or not raw or not expected.matches(raw):
                wrong += 1
            try:
                ref, quote = citation_input(raw, item["quote"])
                check = verify_index(db, case["package"], case["version"], ref, quote)
                if check["citation_status"] != "verified" or check["citation"]["quote"] != quote:
                    errors += 1
                else:
                    refs.append(raw)
            except (ValueError, KeyError, RefboundError):
                errors += 1
        ranking.append(refs)
    return dict(
        scope=ok, citations=total, failed=errors, wrong=wrong, rank=rank_metrics(ranking, case)
    )
