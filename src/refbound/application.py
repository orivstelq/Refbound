"""Shared local operations for the CLI and the read-only MCP boundary."""

import json
import math
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from refbound.api_compare import Comparison, compare
from refbound.api_store import ApiReference, verify_api_citation
from refbound.embeddings import REPRESENTATION, Embedded
from refbound.inputs import InputError
from refbound.policy import (
    WINDOW_RULES,
    Calibration,
    load_policy,
    require_compatible,
    retrieval_fingerprint,
)
from refbound.ranking import RetrievalSettings
from refbound.reranker import RerankSettings
from refbound.retrieval import Mode, QueryResult, TrustRun, query
from refbound.store import CitationReference, verify_citation

Reference = CitationReference | ApiReference


def configured_policy(
    path: Path, retrieval: RetrievalSettings, reranker: RerankSettings
) -> Calibration:
    policy = load_policy(path)
    require_compatible(
        policy,
        REPRESENTATION.fingerprint(),
        retrieval_fingerprint(
            "hybrid", retrieval, reranker, True, contextual=policy.decision_rules == WINDOW_RULES
        ),
        reranker,
    )
    return policy


def query_index(
    database: Path,
    package: str,
    question: str,
    embed: Callable[[bytes], Embedded],
    retrieval: RetrievalSettings,
    trust: TrustRun | None,
    *,
    version: str | None,
    symbol: str | None = None,
    mode: Mode = "hybrid",
    lockfile: Path | None = None,
    limit: int | None = None,
) -> QueryResult:
    return query(
        database,
        package,
        question,
        pin=version,
        lockfile=lockfile,
        symbol=symbol,
        mode=mode,
        result_limit=limit,
        settings=retrieval,
        embed_query=embed,
        trust=trust,
    )


def compare_index(
    database: Path, package: str, old: str, new: str, symbol: str
) -> tuple[Comparison, dict[str, Any]]:
    report = compare(database, package, old, new, symbol)
    return report, comparison_payload(report)


def comparison_payload(report: Comparison) -> dict[str, Any]:
    result = asdict(report)
    result["from"] = result.pop("before")
    result["to"] = result.pop("after")
    return result


def decode_json(text: str) -> Any:
    """Read one unambiguous JSON value at the local wire boundary."""

    def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object member")
            result[key] = value
        return result

    value = json.loads(text, object_pairs_hook=unique_fields)
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, str):
            item.encode("utf-8")
        elif isinstance(item, float) and not math.isfinite(item):
            raise ValueError("nonfinite JSON number")
    return value


def citation_input(reference: object, quote: object) -> tuple[Reference, str]:
    if not isinstance(reference, dict) or not isinstance(quote, str):
        raise InputError("provide an exported citation reference and exact quote")
    identifier = reference.get("reference_id")
    if not isinstance(identifier, str):
        raise InputError("citation reference must have a typed reference ID")
    constructor: type[ApiReference] | type[CitationReference]
    if identifier.startswith("refbound:a1:"):
        constructor = ApiReference
    elif identifier.startswith("refbound:c1:"):
        constructor = CitationReference
    else:
        raise InputError("unsupported citation reference type")
    try:
        return constructor(**reference), quote
    except TypeError as error:
        raise InputError("citation reference fields do not match its type") from error


def verify_index(
    database: Path, package: str, version: str, reference: Reference, quote: str
) -> dict[str, Any]:
    citation = (
        verify_api_citation(database, package, version, reference, quote)
        if isinstance(reference, ApiReference)
        else verify_citation(database, package, version, reference, quote)
    )
    return {"citation_status": "verified", "citation": asdict(citation)}
