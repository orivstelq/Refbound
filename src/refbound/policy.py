"""Versioned calibration metadata and an explainable selective evidence policy."""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path

from refbound.inputs import RefboundError
from refbound.lifecycle import current_status, release_context, status_question
from refbound.polarity import _facet, scoped_polarity
from refbound.propositions import explicit_proposition, lifecycle_intent
from refbound.ranking import RetrievalSettings
from refbound.reranker import RerankSettings, reranker_fingerprint
from refbound.resolution import Diagnostic
from refbound.signals import FEATURE_VERSION, CandidateSignals
from refbound.store import Citation
from refbound.windows import Window

POLICY_SCHEMA = 1
RULES = (
    "quality-and-overlap; explicit-symbol; exclude-truncation-warnings-conflicts; facet-coverage-v1"
)
SCOPED_RULES = RULES + "; scoped-polarity-v1"
LIFECYCLE_RULES = SCOPED_RULES + "; lifecycle-v7"
PROPOSITION_RULES = RULES + "; lifecycle-v7; explicit-propositions-v1"
WINDOW_RULES = PROPOSITION_RULES + "; scoped-window-v3"
_KNOWN_RULES = (WINDOW_RULES, RULES, SCOPED_RULES, LIFECYCLE_RULES, PROPOSITION_RULES)
DEFAULT_POLICY = Path(__file__).with_name("policies") / "m3-v1.json"
MINILM_ANSWER_POLICY = DEFAULT_POLICY.with_name("minilm-windows.json")


def digest_json(data: object) -> str:
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def retrieval_fingerprint(
    mode: str,
    settings: RetrievalSettings,
    reranking: RerankSettings,
    include_symbols: bool,
    *,
    contextual: bool = False,
) -> str:
    parameters = asdict(reranking)
    if reranking.profile == "m3-v1":
        # The original configuration predates named profiles. Keep its digest stable.
        del parameters["profile"]
    return digest_json(
        {
            "mode": mode,
            "retrieval": asdict(settings),
            "reranker": parameters,
            "include_symbols": include_symbols,
            "candidate_assembly": (
                "scoped-rrf-minilm-truncated-bm25-6-v1"
                if contextual
                else "rrf-prefix-first-verified-citation-v1"
            ),
        }
    )


@dataclass(frozen=True)
class Thresholds:
    score: float
    overlap: float
    margin: float

    def __post_init__(self) -> None:
        values = self.score, self.overlap, self.margin
        if (
            any(type(value) not in {float, int} for value in values)
            or not -100 <= self.score <= 100
            or not 0 < self.overlap <= 1
            or not 0 <= self.margin <= 100
        ):
            raise RefboundError("invalid calibration score, overlap or margin threshold")


@dataclass(frozen=True)
class Calibration:
    policy_schema_version: int
    reranker_artifact: str
    reranker_revision: str
    reranker_fingerprint: str
    embedding_fingerprint: str
    retrieval_fingerprint: str
    feature_version: str
    calibration_digest: str
    sample_counts: dict[str, int]
    thresholds: Thresholds
    decision_rules: str

    def fingerprint(self) -> str:
        return digest_json(asdict(self))


def load_policy(path: Path) -> Calibration:
    try:
        if not path.is_file():
            raise RefboundError("calibration policy must be a readable regular file")
        with path.open("rb") as file:
            raw = file.read(16385)
        if len(raw) > 16384:
            raise RefboundError("calibration policy exceeds its 16 KiB limit")
        data = json.loads(raw)
        thresholds = Thresholds(**data.pop("thresholds"))
        policy = Calibration(**data, thresholds=thresholds)
        counts = policy.sample_counts
        if (
            type(policy.policy_schema_version) is not int
            or policy.policy_schema_version != POLICY_SCHEMA
            or policy.feature_version != FEATURE_VERSION
            or policy.decision_rules not in _KNOWN_RULES
            or not all(
                isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
                for value in (
                    policy.reranker_fingerprint,
                    policy.embedding_fingerprint,
                    policy.retrieval_fingerprint,
                    policy.calibration_digest,
                )
            )
            or not isinstance(counts, dict)
            or set(counts) != {"full", "partial", "none", "unavailable"}
            or any(type(value) is not int or not 0 <= value <= 10000 for value in counts.values())
            or not sum(counts.values())
        ):
            raise RefboundError(
                "incompatible policy schema, feature version, rules, or sample counts"
            )
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        RefboundError,
    ) as error:
        raise RefboundError(
            f"invalid calibration policy: {error}; select a compatible --policy file"
        ) from error
    return policy


def require_compatible(
    policy: Calibration, embedding: str, retrieval: str, reranker: RerankSettings
) -> None:
    if (
        policy.reranker_artifact != reranker.manifest.repository
        or policy.reranker_revision != reranker.manifest.revision
        or policy.reranker_fingerprint != reranker_fingerprint(reranker.manifest)
        or policy.embedding_fingerprint != embedding
        or policy.retrieval_fingerprint != retrieval
    ):
        raise RefboundError(
            "calibration does not match the model or retrieval configuration; "
            "use a compatible --policy or explicitly request --retrieval-only"
        )


@dataclass(frozen=True)
class DecisionSignals:
    candidate_count: int
    top_score: float | None
    score_margin: float | None
    agreeing_candidates: int
    relevant_candidates: int
    explicit_symbol: str | None
    explicit_symbol_present: bool | None
    missing_identifier_hints: tuple[str, ...]
    query_truncated: bool
    truncated_passages: int
    untrusted_passages: int
    polarity_conflicts: int
    supported_facets: tuple[str, ...]
    missing_requirements: tuple[str, ...]
    windows: dict[str, Window] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    verdict: str
    accepted: tuple[str, ...]
    diagnostics: tuple[Diagnostic, ...]
    signals: DecisionSignals


def decide(
    rows: Sequence[CandidateSignals],
    facets: tuple[str, ...],
    explicit_symbol: str | None,
    hints: frozenset[str],
    embedding_truncated: bool,
    thresholds: Thresholds,
    limit: int,
    *,
    scoped_sources: dict[str, Citation] | None = None,
    resolve_lifecycle: bool = False,
    resolve_propositions: bool = False,
    trace: Callable[[str, object], None] | None = None,
) -> Decision:
    query_truncated = embedding_truncated or any(row.relevance.query_truncated for row in rows)
    eligible = [
        row
        for row in rows
        if not row.warnings and not row.relevance.passage_truncated and row.explicit_symbol_present
    ]
    excluded: set[str] = set()
    intent = lifecycle_intent if resolve_propositions else status_question
    if resolve_lifecycle and scoped_sources is not None and any(map(intent, facets)):
        # Keep undated notices in the eligible history for conflict checks,
        # but never let them set the margin or supply evidence.
        excluded = {
            row.candidate_id
            for row in rows
            if release_context(scoped_sources[row.candidate_id]) in ("excluded", "unresolved")
        }
        rows = [row for row in rows if row.candidate_id not in excluded]
    top = rows[0].relevance.score if rows else None
    margin = top - rows[1].relevance.score if top is not None and len(rows) > 1 else None
    passing = [
        row
        for row in eligible
        if row.candidate_id not in excluded and row.relevance.score >= thresholds.score
    ]
    proposition_conflicts: set[int] = set()
    verified_propositions: set[int] = set()
    if scoped_sources is not None:
        if not resolve_propositions:
            passing = scoped_polarity(passing, facets, scoped_sources)
        if resolve_lifecycle or resolve_propositions:
            # Decide applicability before the first covering row wins. A newer
            # notice below the score floor can veto stale advice, never qualify.
            history = {r.candidate_id: scoped_sources[r.candidate_id] for r in eligible}
            for index, facet in enumerate(facets):
                if resolve_propositions:
                    proposition, conflict = explicit_proposition(facet, history)
                    if not (proposition or conflict or lifecycle_intent(facet)):
                        continue
                    if conflict:
                        proposition_conflicts.add(index)
                    if proposition:
                        verified_propositions.add(index)
                    selected = proposition.source_id if proposition else None
                else:
                    status = status_question(facet)
                    if status is None:
                        continue
                    match = current_status(status, history)
                    selected = match[0] if match else None
                passing = [
                    _facet(row, index, float(row.candidate_id == selected)) for row in passing
                ]
    conflicts = proposition_conflicts | {
        index
        for row in passing
        for index, (overlap, conflict) in enumerate(
            zip(row.coverage, row.polarity_conflicts, strict=True)
        )
        if overlap >= thresholds.overlap and conflict
    }
    supported: set[int] = set()
    accepted: list[str] = []
    eligibility = 0
    margin_passes = margin is None or margin >= thresholds.margin
    if trace is not None:
        trace(
            "evidence_policy",
            {
                "facets": facets,
                "thresholds": thresholds,
                "rows": rows,
                "history_exclusions": sorted(excluded),
                "passing": passing,
                "conflicting_facets": [facets[index] for index in sorted(conflicts)],
                "verified_propositions": [facets[index] for index in sorted(verified_propositions)],
                "margin_passes": margin_passes,
                "query_truncated": query_truncated,
            },
        )
    if not query_truncated:
        for row in passing:
            covered = {
                index
                for index, overlap in enumerate(row.coverage)
                if overlap >= thresholds.overlap
                and index not in conflicts
                # A close relevance score does not override an exact
                # proposition. Check opposing statements across the pool.
                and (margin_passes or index in verified_propositions)
                and (row.agreement or overlap >= 0.8)
            }
            if covered:
                eligibility += 1
                if covered - supported and len(accepted) < limit:
                    accepted.append(row.candidate_id)
                    supported.update(covered)
    explicit_present = any(row.explicit_symbol_present for row in rows) if explicit_symbol else None
    missing = tuple(facet for index, facet in enumerate(facets) if index not in supported)
    signals = DecisionSignals(
        len(rows),
        top,
        margin,
        sum(row.agreement for row in rows),
        eligibility,
        explicit_symbol,
        explicit_present,
        tuple(sorted(hints - {hint for row in rows for hint in row.matched_hints})),
        query_truncated,
        sum(row.relevance.passage_truncated for row in rows),
        sum(bool(row.warnings) for row in rows),
        len(conflicts),
        tuple(facet for index, facet in enumerate(facets) if index in supported),
        missing,
    )
    if accepted and not missing:
        return Decision(
            "SUFFICIENT_EVIDENCE",
            tuple(accepted),
            (
                Diagnostic(
                    "SUPPORTED_FACETS",
                    "all explicit question facets passed the calibrated criteria",
                ),
            ),
            signals,
        )
    if accepted and len(facets) > 1 and missing:
        return Decision(
            "PARTIAL_EVIDENCE",
            tuple(accepted),
            (Diagnostic("MISSING_FACETS", "some explicit question facets lack verified support"),),
            signals,
        )
    reasons = []
    if not rows:
        reasons.append(
            Diagnostic("NO_CANDIDATES", "the resolved snapshot has no matching candidates")
        )
    if query_truncated:
        reasons.append(Diagnostic("QUERY_TRUNCATED", "model input omitted part of the question"))
    if explicit_present is False:
        reasons.append(
            Diagnostic("EXPLICIT_SYMBOL_MISSING", "the requested exact symbol is absent")
        )
    if conflicts:
        reasons.append(
            Diagnostic("POLARITY_UNRESOLVED", "relevant source text has unresolved polarity")
        )
    if signals.untrusted_passages:
        reasons.append(
            Diagnostic("UNTRUSTED_SOURCE", "one or more passages raised content warnings")
        )
    if signals.truncated_passages:
        reasons.append(
            Diagnostic("PASSAGE_TRUNCATED", "one or more passages exceeded the pair budget")
        )
    if not reasons or rows:
        reasons.append(
            Diagnostic("SUPPORT_BELOW_THRESHOLD", "no complete supported facet passed the policy")
        )
    return Decision("INSUFFICIENT_EVIDENCE", (), tuple(reasons), signals)
