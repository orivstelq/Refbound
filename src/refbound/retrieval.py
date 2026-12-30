"""Read-only, exact-snapshot retrieval and source validation."""

import math
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from time import monotonic
from typing import Literal

from refbound.database import BASE_SCHEMA_VERSION, connection, schema_version, transaction
from refbound.embeddings import REPRESENTATION, Embedded
from refbound.focus import FOCUS_POOL, focused_inputs
from refbound.inputs import InputError, Limits, RefboundError
from refbound.lifecycle import status_question
from refbound.policy import (
    LIFECYCLE_RULES,
    PROPOSITION_RULES,
    SCOPED_RULES,
    WINDOW_RULES,
    Calibration,
    DecisionSignals,
    decide,
    load_policy,
    require_compatible,
    retrieval_fingerprint,
)
from refbound.ranking import (
    Component,
    Match,
    RetrievalSettings,
    lexical_query,
    query_symbols,
    symbol_score,
    weighted_rrf,
)
from refbound.reranker import Relevance, RerankSettings, Score, reranker_fingerprint
from refbound.resolution import Diagnostic, resolve_version
from refbound.scoped_bm25 import ScopeBudgetExceeded, scoped_matches
from refbound.signals import candidate_signals, facets, reranker_input, warnings
from refbound.store import Binding, Citation, citations, lookup_version
from refbound.support import contextual_decision
from refbound.vectors import (
    Representation,
    find_representation,
    partition_knn_sql,
    validate_embedding,
    validate_partition,
)

Mode = Literal["hybrid", "bm25", "bm25-scoped", "dense"]
Trace = Callable[[str, object], None]
RESPONSE_SCHEMA_VERSION = 2


@dataclass(frozen=True)
class TrustRun:
    score: Score
    settings: RerankSettings = RerankSettings()
    policy_path: Path | None = None
    diagnostic_candidates: bool = False
    calibration: Calibration | None = None
    policy_error: str | None = None
    trace: Trace | None = None
    focused: bool = False


@dataclass(frozen=True)
class RerankMatch:
    score: float
    rank: int
    citation_reference_id: str
    query_truncated: bool
    passage_truncated: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    candidate_id: str
    scope: Binding
    components: dict[str, Component]
    fusion_score: float
    occurrence_count: int
    occurrences: tuple[Citation, ...]
    retrieval_rank: int = 0
    final_rank: int = 0
    reranker: RerankMatch | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class QueryResult:
    schema_version: int
    requested_package: str
    requested_version: str | None
    scope: Binding | None
    mode: Mode
    representation_fingerprint: str | None
    verdict: str
    sufficiency: str
    diagnostics: tuple[Diagnostic, ...]
    evidence: tuple[Evidence, ...]
    candidate_count: int
    channel_counts: dict[str, int]
    response_schema_version: int = RESPONSE_SCHEMA_VERSION
    database_schema_version: int = BASE_SCHEMA_VERSION
    reranker_fingerprint: str | None = None
    policy_fingerprint: str | None = None
    calibration_scope: str | None = None
    decision_signals: DecisionSignals | None = None
    diagnostic_candidates: tuple[Evidence, ...] = ()


class RetrievalError(RefboundError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def bm25_matches(
    db: sqlite3.Connection,
    snapshot: int,
    expression: str,
    limit: int,
    *,
    migration_docs: bool = False,
) -> list[Match]:
    if not expression:
        return []
    matches: dict[str, Match] = {}
    for digest, occurrence, score, valid in db.execute(
        """
        SELECT o.chunk_sha256, o.id, bm25(occurrence_fts, 1.0, 2.0),
               (s.snapshot_id = o.snapshot_id AND f.snapshot_id = o.snapshot_id
                AND f.text = o.text AND f.heading_text = o.heading_text)
        FROM occurrence_fts f
        JOIN occurrences o ON o.id = f.rowid
        LEFT JOIN source_files s ON s.id = o.file_id
        WHERE occurrence_fts MATCH ? AND o.snapshot_id = ?
          AND (NOT ? OR lower(s.path) LIKE '%changelog%' OR lower(s.path) LIKE '%migration%'
                     OR lower(s.path) LIKE '%upgrade%' OR lower(s.path) LIKE '%release%'
                     OR lower(s.path) LIKE '%changes%')
        ORDER BY 3 ASC, o.chunk_sha256, s.path COLLATE BINARY, o.start_byte
        LIMIT ?
        """,
        (expression, snapshot, migration_docs, Limits().chunks + 1),
    ):
        if valid != 1 or not math.isfinite(score):
            raise RetrievalError(
                "FTS_MEMBERSHIP_INVALID", "an FTS row disagrees with its occurrence"
            )
        matches.setdefault(digest, Match(digest, score, occurrence))
        if len(matches) == limit:
            break
    return list(matches.values())


def symbol_matches(
    db: sqlite3.Connection, snapshot: int, identifiers: frozenset[str], limit: int
) -> list[Match]:
    if not identifiers:
        return []
    matches: dict[str, Match] = {}
    deadline = monotonic() + 3
    bytes_seen = 0
    for count, (digest, occurrence, text, heading) in enumerate(
        db.execute(
            """
            SELECT o.chunk_sha256, o.id, o.text, o.heading_text
            FROM occurrences o JOIN source_files f ON f.id = o.file_id
            WHERE o.snapshot_id = ? AND f.snapshot_id = ?
            ORDER BY f.path COLLATE BINARY, o.start_byte
            LIMIT ?
            """,
            (snapshot, snapshot, Limits().chunks + 1),
        ),
        start=1,
    ):
        bytes_seen += len(text.encode("utf-8")) + len(heading.encode("utf-8"))
        if count > Limits().chunks or bytes_seen > 80 * 1024 * 1024 or monotonic() > deadline:
            raise RetrievalError(
                "QUERY_BUDGET_EXCEEDED", "exact-symbol scan exceeded its work limit"
            )
        score = symbol_score(text, identifiers) + symbol_score(heading, identifiers)
        if score and (digest not in matches or score > matches[digest].score):
            matches[digest] = Match(digest, float(score), occurrence)
    return sorted(matches.values(), key=lambda item: (-item.score, item.chunk))[:limit]


def dense_matches(
    db: sqlite3.Connection,
    scope: Binding,
    rep_id: int,
    expected: int,
    vector: bytes,
    settings: RetrievalSettings,
) -> list[Match]:
    limit = settings.candidate_limit
    requested = min(expected, limit + settings.tie_budget + 1)
    if not requested:
        return []
    rows = db.execute(partition_knn_sql(rep_id), (vector, requested, scope.snapshot_id)).fetchall()
    if len(rows) != requested:
        raise RetrievalError(
            "VECTOR_INDEX_INVALID", "vec0 did not return the expected partition rows"
        )
    if len(rows) > limit and expected > requested and rows[limit - 1][1] == rows[-1][1]:
        raise RetrievalError(
            "DENSE_CUTOFF_TIE", "dense cutoff exceeds the deterministic tie budget"
        )
    matches = []
    seen: set[str] = set()
    for row_id, distance in rows:
        row = db.execute(
            """
            SELECT v.chunk_sha256 FROM vector_entries v
            WHERE v.id = ? AND v.representation_id = ? AND v.snapshot_id = ? AND EXISTS (
                SELECT 1 FROM occurrences o
                WHERE o.snapshot_id = v.snapshot_id AND o.chunk_sha256 = v.chunk_sha256
            )
            """,
            (row_id, rep_id, scope.snapshot_id),
        ).fetchone()
        if row is None or row[0] in seen or not math.isfinite(distance):
            raise RetrievalError(
                "VECTOR_INDEX_INVALID", "an invalid vec0 match has no scoped mapping"
            )
        seen.add(row[0])
        matches.append(Match(row[0], distance))
    return sorted(matches, key=lambda item: (item.score, item.chunk))[:limit]


def _ready(db: sqlite3.Connection, scope: Binding, rep: Representation) -> tuple[int, int]:
    try:
        rep_id = find_representation(db, rep)
        if (
            rep_id is None
            or not db.execute(
                "SELECT 1 FROM vector_coverage WHERE representation_id = ? AND snapshot_id = ?",
                (rep_id, scope.snapshot_id),
            ).fetchone()
        ):
            raise RetrievalError(
                "VECTOR_COVERAGE_MISSING",
                "run build-vectors for this exact snapshot and representation, "
                "or select --mode bm25",
            )
        return rep_id, validate_partition(db, rep_id, scope.snapshot_id, rep)
    except RetrievalError:
        raise
    except (RefboundError, sqlite3.Error) as error:
        raise RetrievalError("VECTOR_INDEX_INVALID", str(error)) from error


def _question(question: str) -> bytes:
    try:
        raw = question.encode("utf-8")
    except UnicodeError as error:
        raise InputError("question must be valid UTF-8") from error
    if not question.strip() or len(raw) > 4096 or b"\0" in raw:
        raise InputError("question must be nonempty UTF-8 of at most 4096 bytes without NUL")
    return raw


def query(
    path: Path,
    package: str,
    question: str,
    *,
    pin: str | None = None,
    lockfile: Path | None = None,
    symbol: str | None = None,
    mode: Mode = "hybrid",
    result_limit: int | None = None,
    settings: RetrievalSettings = RetrievalSettings(),
    embed_query: Callable[[bytes], Embedded] | None = None,
    representation: Representation = REPRESENTATION,
    include_symbols: bool = True,
    trust: TrustRun | None = None,
    migration_docs: bool = False,
) -> QueryResult:
    raw_question = _question(question)
    if mode not in {"hybrid", "bm25", "bm25-scoped", "dense"}:
        raise InputError("retrieval mode must be hybrid, bm25, bm25-scoped, or dense")
    if mode == "bm25-scoped" and trust is not None:
        raise InputError("bm25-scoped is a retrieval-only mode")
    if migration_docs and (mode != "bm25" or trust is not None):
        raise InputError("migration documentation requires lexical retrieval without a policy")
    cap = settings.result_limit if result_limit is None else result_limit
    if type(cap) is not int or not 1 <= cap <= 30:
        raise InputError("query result limit must be an integer from 1 to 30")
    if (
        trust
        and trust.focused
        and (
            mode != "hybrid"
            or trust.settings.profile != "minilm-v1"
            or cap > FOCUS_POOL
            or trust.policy_path is not None
            or trust.calibration is not None
            or trust.policy_error is not None
            or trust.diagnostic_candidates
        )
    ):
        raise InputError(
            "focused ranking requires uncalibrated MiniLM hybrid retrieval and limit <= 10"
        )
    requested_package, requested_version = package[:200], pin[:128] if pin is not None else None
    resolution = resolve_version(package, pin, lockfile)
    scope = None
    fingerprint = None
    database_version = BASE_SCHEMA_VERSION

    def response(
        verdict: str,
        diagnostics: tuple[Diagnostic, ...] = (),
        evidence: tuple[Evidence, ...] = (),
        count: int = 0,
        counts: dict[str, int] | None = None,
    ) -> QueryResult:
        return QueryResult(
            database_version,
            requested_package,
            requested_version,
            scope,
            mode,
            fingerprint,
            verdict,
            "not_assessed",
            diagnostics,
            evidence,
            count,
            counts or {},
            database_schema_version=database_version,
        )

    if resolution.target is None:
        assert resolution.diagnostic is not None
        return response(resolution.verdict, (resolution.diagnostic,))
    target = resolution.target
    expression = lexical_query(question, truncate=True) if mode != "dense" else ""
    identifiers = query_symbols(question if mode == "hybrid" else "", symbol)
    notes = []
    channels: dict[str, list[Match]] = {}
    candidate_cap = settings.candidate_limit
    ticks = 0

    def sql_budget() -> int:
        nonlocal ticks
        ticks += 1
        return int(ticks > 5000)

    # FTS5 and source validation do not use vec0. Avoid loading native vector
    # code or hashing its binary for lexical-only read connections.
    with connection(path, vectors=mode in {"dense", "hybrid"}) as db, transaction(db):
        database_version = schema_version(db)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * 1024 * 1024)
        db.set_progress_handler(sql_budget, 1000)
        try:
            scope = lookup_version(db, target.package, target.version)
            if scope is None:
                return response(
                    "VERSION_UNAVAILABLE",
                    (
                        Diagnostic(
                            "SNAPSHOT_UNAVAILABLE", "the exact package version is not indexed"
                        ),
                    ),
                )
            if trust is not None and trust.policy_error is not None:
                return _trust_failure(
                    response("RANKED_CANDIDATES"), "POLICY_INCOMPATIBLE", trust.policy_error
                )
            if mode in {"hybrid", "dense"}:
                fingerprint = representation.fingerprint()
                rep_id, count = _ready(db, scope, representation)
                channels["dense"] = []
                if count:
                    if embed_query is None:
                        raise RetrievalError(
                            "MODEL_UNAVAILABLE", "the local embedding runtime is missing"
                        )
                    try:
                        embedded = embed_query(raw_question)
                        validate_embedding(representation, embedded.vector)
                    except RefboundError as error:
                        raise RetrievalError("MODEL_UNAVAILABLE", str(error)) from error
                    if embedded.truncated:
                        notes.append(
                            Diagnostic(
                                "QUERY_EMBEDDING_TRUNCATED", "the model used its first 512 tokens"
                            )
                        )
                    channels["dense"] = dense_matches(
                        db, scope, rep_id, count, embedded.vector, settings
                    )
            if mode == "bm25-scoped" or (
                mode == "hybrid" and (trust is None or trust.settings.profile == "minilm-v1")
            ):
                channels["bm25"] = scoped_matches(db, scope.snapshot_id, expression, candidate_cap)
            elif mode != "dense":
                channels["bm25"] = bm25_matches(
                    db, scope.snapshot_id, expression, candidate_cap, migration_docs=migration_docs
                )
            if mode == "hybrid" and include_symbols:
                channels["symbol"] = symbol_matches(
                    db, scope.snapshot_id, identifiers, candidate_cap
                )
            fused = weighted_rrf(channels, settings.weights(), settings.rrf_k)
            results = []
            pool_size = trust.settings.candidate_limit if trust is not None else cap
            if trust is not None and trust.trace is not None:
                trust.trace(
                    "retrieval",
                    {"channels": channels, "fused": fused, "rerank_pool_size": pool_size},
                )
            check_history = trust is not None and (
                trust.settings.profile == "minilm-v1"
                or any(status_question(f) for f in facets(question))
            )
            for rank, item in enumerate(fused[:pool_size], start=1):
                try:
                    count, sources = citations(
                        db,
                        scope,
                        item.chunk,
                        settings.occurrence_limit,
                        item.preferred_occurrence,
                        verify_headings=check_history,
                    )
                except (RefboundError, UnicodeError) as error:
                    raise RetrievalError("PROVENANCE_INVALID", str(error)) from error
                results.append(
                    Evidence(
                        item.chunk,
                        scope,
                        item.components,
                        item.score,
                        count,
                        sources,
                        retrieval_rank=rank,
                        final_rank=rank,
                        warnings=tuple(
                            sorted(
                                {
                                    code
                                    for citation in sources
                                    for code in warnings(reranker_input(citation))
                                }
                            )
                        ),
                    )
                )
            if not results:
                notes.append(
                    Diagnostic(
                        "NO_CANDIDATES", "no scoped candidates matched the selected channels"
                    )
                )
            baseline = response(
                "RANKED_CANDIDATES",
                tuple(notes),
                tuple(results),
                len(fused),
                {name: len(rows) for name, rows in sorted(channels.items())},
            )
        except ScopeBudgetExceeded as error:
            return response(
                "RETRIEVAL_UNAVAILABLE",
                (Diagnostic("SCOPED_BM25_BUDGET_EXCEEDED", str(error)),),
            )
        except RetrievalError as error:
            return response("RETRIEVAL_UNAVAILABLE", (Diagnostic(error.code, str(error)[:500]),))
        except sqlite3.Error as error:
            code = "QUERY_BUDGET_EXCEEDED" if ticks > 5000 else "INDEX_READ_FAILED"
            return response("RETRIEVAL_UNAVAILABLE", (Diagnostic(code, str(error)[:500]),))
        finally:
            db.set_progress_handler(None, 0)
    if trust is None:
        return baseline
    return _trust_result(baseline, question, symbol, settings, include_symbols, cap, trust)


def _trust_result(
    baseline: QueryResult,
    question: str,
    symbol: str | None,
    settings: RetrievalSettings,
    include_symbols: bool,
    limit: int,
    trust: TrustRun,
) -> QueryResult:
    result = replace(baseline, reranker_fingerprint=reranker_fingerprint(trust.settings.manifest))
    policy = trust.calibration
    if trust.policy_path is not None or policy is not None:
        try:
            if trust.policy_path is not None:
                policy = load_policy(trust.policy_path)
            assert policy is not None
            require_compatible(
                policy,
                baseline.representation_fingerprint or "",
                retrieval_fingerprint(
                    baseline.mode,
                    settings,
                    trust.settings,
                    include_symbols,
                    contextual=policy.decision_rules == WINDOW_RULES,
                ),
                trust.settings,
            )
            result = replace(
                result, policy_fingerprint=policy.fingerprint(), calibration_scope="development"
            )
        except RefboundError as error:
            return _trust_failure(result, "POLICY_INCOMPATIBLE", str(error))

    try:
        started = monotonic()
        reranked, relevance = _rerank(question, baseline.evidence, trust)
    except RefboundError as error:
        return _trust_failure(result, "RERANKER_UNAVAILABLE", str(error))
    if trust.focused or (policy and policy.decision_rules == WINDOW_RULES):
        # Keep raw model scores and ranks for the calibrated margin. The
        # final order governs both retrieval and the parent selection pool.
        reranked = tuple(
            replace(item, final_rank=i)
            for i, item in enumerate(sorted(reranked, key=_context_rank), 1)
        )
        relevance = tuple(relevance[item.reranker.rank - 1] for item in reranked if item.reranker)
    if trust.focused:
        try:
            reranked = _focused_order(question, reranked[:FOCUS_POOL], trust, started)
        except RefboundError as error:
            return _trust_failure(result, "RERANKER_UNAVAILABLE", str(error))
        note = Diagnostic(
            "FOCUSED_RANKING",
            "Uncalibrated two-pass mean. Reranker metadata describes the parent.",
        )
        result = replace(result, diagnostics=(*result.diagnostics, note))
    if trust.trace is not None:
        trust.trace("reranking", {"seconds": monotonic() - started, "candidates": reranked})
    if policy is None:
        return replace(result, evidence=reranked[:limit])

    parts = facets(question)
    if len(parts) > 8:
        return _trust_failure(
            result, "FACET_BUDGET_EXCEEDED", "provide at most eight question facets"
        )
    rows = [
        candidate_signals(
            item.candidate_id,
            parts,
            question,
            symbol,
            item.occurrences[0],
            score,
            frozenset(item.components),
        )
        for item, score in zip(reranked, relevance, strict=True)
    ]
    hints = query_symbols(question, None) - ({symbol} if symbol else set())
    decision = decide(
        sorted(rows, key=lambda row: -row.relevance.score),
        parts,
        symbol,
        hints,
        any(note.code == "QUERY_EMBEDDING_TRUNCATED" for note in baseline.diagnostics),
        policy.thresholds,
        limit,
        scoped_sources=(
            {item.candidate_id: item.occurrences[0] for item in reranked}
            if policy.decision_rules
            in (SCOPED_RULES, LIFECYCLE_RULES, PROPOSITION_RULES, WINDOW_RULES)
            else None
        ),
        resolve_lifecycle=policy.decision_rules
        in (LIFECYCLE_RULES, PROPOSITION_RULES, WINDOW_RULES),
        resolve_propositions=policy.decision_rules in (PROPOSITION_RULES, WINDOW_RULES),
        trace=trust.trace,
    )
    if policy.decision_rules == WINDOW_RULES:
        try:
            decision = contextual_decision(
                decision,
                rows,
                {item.candidate_id: item.occurrences[0] for item in reranked},
                parts,
                trust.score,
                limit,
                started + trust.settings.time_budget_seconds,
                trust.trace,
            )
        except RefboundError as error:
            return _trust_failure(result, "RERANKER_UNAVAILABLE", str(error))
    accepted_items = (item for item in reranked if item.candidate_id in decision.accepted)
    accepted = tuple(
        replace(
            item,
            occurrences=item.occurrences[:1],
            warnings=item.reranker.warnings if item.reranker is not None else (),
            final_rank=rank,
        )
        for rank, item in enumerate(accepted_items, start=1)
    )
    return replace(
        result,
        verdict=decision.verdict,
        sufficiency="calibrated",
        evidence=accepted,
        diagnostics=decision.diagnostics,
        decision_signals=decision.signals,
        diagnostic_candidates=reranked[:limit] if trust.diagnostic_candidates else (),
    )


def _rerank(
    question: str, candidates: tuple[Evidence, ...], trust: TrustRun
) -> tuple[tuple[Evidence, ...], tuple[Relevance, ...]]:
    if not candidates:
        return (), ()
    deadline = monotonic() + trust.settings.time_budget_seconds
    scores = trust.score(question, [reranker_input(item.occurrences[0]) for item in candidates])
    if monotonic() >= deadline:
        raise RefboundError("reranker exceeded its time budget")
    _validate_scores(scores, len(candidates))
    ranked = sorted(
        zip(candidates, scores, strict=True),
        key=lambda pair: (
            -pair[1].score,
            pair[0].candidate_id,
        ),
    )
    items = []
    for rank, (item, score) in enumerate(ranked, start=1):
        citation = item.occurrences[0]
        if citation.reference is None:
            raise RefboundError("reranker requires a verified citation reference")
        items.append(
            replace(
                item,
                final_rank=rank,
                reranker=RerankMatch(
                    score.score,
                    rank,
                    citation.reference.reference_id,
                    score.query_truncated,
                    score.passage_truncated,
                    warnings(reranker_input(citation)),
                ),
            )
        )
    return tuple(items), tuple(score for _, score in ranked)


def _validate_scores(scores: list[Relevance], count: int) -> None:
    if len(scores) != count or any(
        not isinstance(score, Relevance)
        or type(score.score) not in {int, float}
        or not math.isfinite(score.score)
        or type(score.query_truncated) is not bool
        or type(score.passage_truncated) is not bool
        for score in scores
    ):
        raise RefboundError("invalid reranker output count or score")


def _focused_order(
    question: str, candidates: tuple[Evidence, ...], trust: TrustRun, started: float
) -> tuple[Evidence, ...]:
    if not candidates:
        return ()
    parents = tuple(item.occurrences[0] for item in candidates)
    inputs = focused_inputs(question, parents)
    deadline = started + trust.settings.time_budget_seconds
    if monotonic() >= deadline:
        raise RefboundError("reranker exceeded its time budget")
    # The first pass already scored this exact query and full occurrence.
    # Never reuse by chunk ID alone, since the heading and occurrence can differ.
    changed = [i for i, parent in enumerate(parents) if inputs[i] != reranker_input(parent)]
    scores = trust.score(question, [inputs[i] for i in changed]) if changed else []
    if monotonic() >= deadline:
        raise RefboundError("reranker exceeded its time budget")
    _validate_scores(scores, len(changed))
    fresh = {
        candidates[i].candidate_id: score.score for i, score in zip(changed, scores, strict=True)
    }

    def mean(item: Evidence) -> float:
        assert item.reranker is not None
        original = item.reranker.score
        return original / 2 + fresh.get(item.candidate_id, original) / 2

    # Stable ties retain the contextual order. Only the full verified occurrence
    # scored in both passes is returned, never its temporary scoring view.
    ranked = sorted(candidates, key=mean, reverse=True)
    return tuple(
        replace(item, final_rank=i, occurrences=item.occurrences[:1])
        for i, item in enumerate(ranked, 1)
    )


def _context_rank(item: Evidence) -> tuple[float, int]:
    """Back off to scoped lexical rank when the model saw only a prefix."""
    match = item.reranker
    assert match is not None
    lexical = item.components.get("bm25")
    bonus = 6.0 / (1 + lexical.rank) if lexical and match.passage_truncated else 0.0
    return -(match.score + bonus), match.rank


def _trust_failure(result: QueryResult, code: str, reason: str) -> QueryResult:
    return replace(
        result,
        verdict="RETRIEVAL_UNAVAILABLE",
        evidence=(),
        diagnostics=(Diagnostic(code, reason[:500]),),
    )
