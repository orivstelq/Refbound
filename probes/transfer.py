"""Development-only routing estimates with entire libraries left out of training."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

State = Literal["full", "partial", "empty", "conflict", "error"]
PathName = Literal["baseline", "plan"]
Bucket = tuple[PathName, bool, bool]


@dataclass(frozen=True)
class Outputs:
    key: str
    library: str
    baseline: State
    plan: State

    def available(self) -> tuple[Bucket, ...]:
        a, b = self.baseline, self.plan
        if "error" in (a, b) or "conflict" in (a, b):
            return ()
        buckets: list[Bucket] = []
        if a in ("full", "partial"):
            buckets.append(("baseline", b != "empty", a == "full"))
        if b in ("full", "partial"):
            buckets.append(("plan", a != "empty", b == "full"))
        return tuple(buckets)


@dataclass(frozen=True)
class Review:
    outputs: Outputs
    baseline_correct: bool
    plan_correct: bool


@dataclass(frozen=True)
class Route:
    key: str
    state: State
    chosen: PathName | None = None
    estimate: Fraction | None = None


def fit(training: Iterable[Review]) -> dict[Bucket, Fraction]:
    counts: Counter[Bucket] = Counter()
    good: Counter[Bucket] = Counter()
    for review in training:
        for bucket in review.outputs.available():
            counts[bucket] += 1
            good[bucket] += (
                review.baseline_correct if bucket[0] == "baseline" else review.plan_correct
            )
    # Uniform beta prior. Sparse buckets should not imply certainty.
    return {k: Fraction(good[k] + 1, n + 2) for k, n in counts.items()}


def route(row: Outputs, estimates: dict[Bucket, Fraction], *, selective: bool) -> Route:
    if "error" in (row.baseline, row.plan):
        return Route(row.key, "error")
    if "conflict" in (row.baseline, row.plan):
        return Route(row.key, "conflict")
    available = row.available()
    if not available:
        return Route(row.key, "empty")

    # Stable ordering breaks equal estimates in favor of the existing answer.
    def reliability(bucket: Bucket) -> Fraction:
        return estimates.get(bucket, Fraction(1, 2))

    best = max(available, key=reliability)
    probability = reliability(best)
    # One point for success, minus four for a false acceptance.
    if selective and 5 * probability <= 4:
        return Route(row.key, "empty", estimate=probability)
    return Route(row.key, row.baseline if best[0] == "baseline" else row.plan, best[0], probability)


def leave_library_out(rows: tuple[Review, ...], *, selective: bool) -> tuple[Route, ...]:
    libraries = {x.outputs.library for x in rows}
    if not all(libraries) or len(libraries) < 2 or len({x.outputs.key for x in rows}) != len(rows):
        raise ValueError("expected unique cases across multiple libraries")
    # Neither correctness flag for the target library can reach its estimator.
    models = {lib: fit(x for x in rows if x.outputs.library != lib) for lib in libraries}
    return tuple(route(x.outputs, models[x.outputs.library], selective=selective) for x in rows)
