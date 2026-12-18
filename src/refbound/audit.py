"""Review a caller-selected API surface without inferring runtime compatibility."""

from dataclasses import asdict
from pathlib import Path
from typing import Any

from refbound.api_compare import Comparison, compare_many
from refbound.api_types import import_name
from refbound.application import comparison_payload
from refbound.inputs import InputError
from refbound.resolution import resolve_version

MAX_SYMBOLS = 32


def _validate(package: str, old: str, new: str, symbols: tuple[str, ...]) -> None:
    if not 1 <= len(symbols) <= MAX_SYMBOLS:
        raise InputError(f"audit requires 1 to {MAX_SYMBOLS} symbols")
    for side, pin in (("from", old), ("to", new)):
        resolved = resolve_version(package, pin, None)
        if resolved.target is None:
            detail = resolved.diagnostic.message if resolved.diagnostic else "invalid version"
            raise InputError(f"audit {side}: {detail}; supply an exact PEP 440 version")
    for i, symbol in enumerate(symbols, 1):
        try:
            parts = import_name(symbol).split(".")
        except InputError as error:
            raise InputError(f"audit symbol {i}: {error} (maximum 512 characters)") from error
        if any(part.startswith("_") and part not in {"__init__", "__new__"} for part in parts):
            raise InputError(f"audit symbol {i}: supply a public name")
        if symbol in symbols[: i - 1]:
            raise InputError(f"audit symbol {i}: duplicate name {symbol!r}")


def _finding(report: Comparison) -> dict[str, Any]:
    endpoints = (report.before, report.after)
    impacts = {change.impact for change in report.changes}
    reasons = []
    if any(side.completeness == "invalid" for side in endpoints):
        status = "INVALID"
    elif any(side.status == "UNAVAILABLE" for side in endpoints):
        status = "UNAVAILABLE"
    elif "BREAKING" in impacts:
        status = "BREAKING"
    elif "UNKNOWN" in impacts:
        status = "UNKNOWN"
    elif all(side.status == "ABSENT" for side in endpoints):
        status = "ABSENT"
    elif all(change.label == "UNCHANGED" for change in report.changes):
        status = "UNCHANGED"
    else:
        status = "CHANGED"

    if any(side.completeness == "partial" for side in endpoints):
        reasons.append("PARTIAL_INVENTORY")
    if status in {"INVALID", "UNAVAILABLE", "ABSENT"}:
        reasons.append(status)
    if "UNKNOWN" in impacts:
        reasons.append("UNRESOLVED_COMPARISON")
    if "POTENTIALLY_BREAKING" in impacts:
        reasons.append("POTENTIALLY_BREAKING")
    return {"status": status, "review_reasons": reasons, "comparison": comparison_payload(report)}


def audit_index(
    database: Path, package: str, old: str, new: str, symbols: tuple[str, ...]
) -> dict[str, Any]:
    _validate(package, old, new, symbols)
    reports = compare_many(database, package, old, new, symbols)
    findings = [_finding(report) for report in reports]
    first = reports[0]
    return {
        "schema_version": 1,
        "database_schema_version": first.database_schema_version,
        "requested": {"package": package, "from": old, "to": new, "symbols": symbols},
        "resolved": {
            "from": asdict(first.before.scope) if first.before.scope else None,
            "to": asdict(first.after.scope) if first.after.scope else None,
        },
        "summary": {
            "symbols": len(reports),
            "breaking_changes": sum(
                change.impact == "BREAKING" for report in reports for change in report.changes
            ),
            "breaking_symbols": sum(item["status"] == "BREAKING" for item in findings),
            "needs_review": sum(bool(item["review_reasons"]) for item in findings),
            "invalid_symbols": sum(item["status"] == "INVALID" for item in findings),
        },
        "results": findings,
    }
