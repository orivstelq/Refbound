"""Deterministic scope, ranking and isolation checks for new evaluation records."""

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from refbound.inputs import InputError, exact_version, repository_key


@dataclass(frozen=True)
class SnapshotIdentity:
    package: str
    version: str
    repository: str
    commit: str

    def __post_init__(self) -> None:
        target = exact_version(self.package, self.version)
        object.__setattr__(self, "package", target.package)
        object.__setattr__(self, "version", target.version_key)
        repository_key(self.repository)
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", self.commit):
            raise ValueError("expected a full Git commit ID")

    def matches(self, candidate: Mapping[str, Any]) -> bool:
        try:
            return self == SnapshotIdentity(
                candidate["package"],
                candidate["version"],
                candidate["repository"],
                candidate["commit"],
            )
        except (InputError, KeyError, TypeError, ValueError):
            return False


@dataclass(frozen=True)
class SourceSpan:
    scope: SnapshotIdentity
    path: str
    digest: str
    start: int
    end: int

    def __post_init__(self) -> None:
        if not (0 <= self.start < self.end and re.fullmatch(r"[a-f0-9]{64}", self.digest)):
            raise ValueError("invalid source anchor")

    def contains(self, ref: Mapping[str, Any]) -> bool:
        return (
            self.scope.matches(ref)
            and ref["source_path"] == self.path
            and ref["source_sha256"] == self.digest
            and 0 <= ref["start_byte"] <= self.start < self.end <= ref["end_byte"]
        )

    def overlaps(self, other: "SourceSpan") -> bool:
        return (
            self.scope.repository == other.scope.repository
            and self.path == other.path
            and self.digest == other.digest  # Identical bytes may persist across commits.
            and max(self.start, other.start) < min(self.end, other.end)
        )


def rank_metrics(
    results: Iterable[Iterable[Mapping[str, Any]]], anchors: Iterable[SourceSpan]
) -> list[float] | None:
    """Score the first ten emitted ranks. Duplicate anchors never earn another gain."""
    targets = set(anchors)
    if not targets:
        return None
    found: set[SourceSpan] = set()
    recall = reciprocal_rank = discounted_gain = 0.0
    for rank, refs in enumerate(results, 1):
        if rank > 10:
            break
        hits = {anchor for ref in refs for anchor in targets - found if anchor.contains(ref)}
        if not hits:
            continue
        found.update(hits)
        if rank <= 5:
            recall += len(hits) / len(targets)
        if not reciprocal_rank:
            reciprocal_rank = 1 / rank
        discounted_gain += 1 / math.log2(rank + 1)
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(10, len(targets)) + 1))
    return [recall, reciprocal_rank, discounted_gain / ideal]


def demo_spans(corpus: Mapping[str, Any]) -> Iterable[SourceSpan]:
    for library in corpus["libraries"]:
        for release in library["versions"]:
            scope = SnapshotIdentity(
                library["package"], release["version"], library["repository"], release["commit"]
            )
            for file in release["files"]:
                for passage in file["passages"]:
                    yield SourceSpan(scope, file["path"], file["source_sha256"], *passage["bytes"])


def _question_tokens(text: str) -> list[str]:
    # Version spelling does not distinguish otherwise identical intents.
    text = re.sub(r"\bv?\d+(?:\.\d+)+\b", " VERSION ", text.casefold())
    return re.findall(r"\w+", text)


def near_duplicate(left: str, right: str) -> bool:
    a, b = _question_tokens(left), _question_tokens(right)
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    a_set, b_set = set(a), set(b)
    return len(a_set & b_set) / len(a_set | b_set) >= 0.8


@dataclass(frozen=True)
class DatasetItem:
    id: str
    package: str
    group: str
    question: str
    anchors: tuple[SourceSpan, ...] = ()
    version: str | None = None

    def __post_init__(self) -> None:
        if self.version is not None:
            scope = exact_version(self.package, self.version)
            object.__setattr__(self, "package", scope.package)
            object.__setattr__(self, "version", scope.version_key)


def check_isolation(
    cases: Iterable[DatasetItem],
    exposed: Iterable[DatasetItem],
    browser: Iterable[SourceSpan],
) -> None:
    """Reject duplicate rows, split topic families and overlaps with exposed sources."""
    held = tuple(cases)
    history = tuple(exposed)
    browser_spans = tuple(browser)
    if len({item.id for item in held}) != len(held):
        raise ValueError("duplicate evaluation IDs")
    for case in held:
        if any(anchor.overlaps(span) for anchor in case.anchors for span in browser_spans):
            raise ValueError(f"{case.id}: source overlaps the browser corpus")
        for previous in history:
            if (
                _question_tokens(case.question) == _question_tokens(previous.question)
                or (
                    case.package == previous.package
                    and (
                        case.group == previous.group
                        or near_duplicate(case.question, previous.question)
                    )
                )
                or any(a.overlaps(b) for a in case.anchors for b in previous.anchors)
            ):
                raise ValueError(f"{case.id}: overlaps exposed case {previous.id}")
    for left, right in combinations(held, 2):
        if left.package != right.package:
            continue
        related = near_duplicate(left.question, right.question) or any(
            a.overlaps(b) for a in left.anchors for b in right.anchors
        )
        if related and left.group != right.group:
            raise ValueError(f"{left.id} and {right.id}: related cases require one group")
        same_pin = left.version is not None and left.version == right.version
        same_snapshot = (
            left.anchors and right.anchors and left.anchors[0].scope == right.anchors[0].scope
        )
        if (same_pin or same_snapshot) and _question_tokens(left.question) == _question_tokens(
            right.question
        ):
            raise ValueError(f"{left.id} and {right.id}: duplicate question in one scope")
