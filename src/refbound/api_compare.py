"""Exact-version structural API comparisons independent of model inference."""

import ast
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

import griffe

from refbound.annotations import optional_equivalent
from refbound.api_store import (
    ApiCitation,
    ApiInventory,
    ApiScope,
    _verify_blob,
    check_inventory,
    citations,
    get_inventory,
    get_symbol,
    logical_scope,
)
from refbound.api_types import ANALYZER, Issue, Parameter, Symbol, import_name
from refbound.database import connection, schema_version, transaction
from refbound.inputs import RefboundError
from refbound.resolution import Diagnostic, resolve_version
from refbound.store import Binding, lookup_version

_POS = {"positional_only", "positional_or_keyword"}
_KEY = {"positional_or_keyword", "keyword_only"}
_VAR = {"var_positional", "var_keyword"}


@dataclass(frozen=True)
class Change:
    label: str
    impact: str
    subject: str
    before: str | None = None
    after: str | None = None
    basis: str = ""


@dataclass(frozen=True)
class Endpoint:
    requested_version: str
    scope: ApiScope | None
    status: str
    completeness: str
    import_package: str | None = None
    analyzer: str | None = None
    symbol: Symbol | None = None
    evidence: tuple[ApiCitation, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()
    issues: tuple[Issue, ...] = ()
    absence_basis: str | None = None


@dataclass(frozen=True)
class Comparison:
    schema_version: int
    database_schema_version: int
    requested_package: str
    symbol: str
    before: Endpoint
    after: Endpoint
    changes: tuple[Change, ...]
    diagnostics: tuple[Diagnostic, ...] = ()


def known_noncallable(endpoint: Endpoint) -> bool:
    """Prove a literal assignment from cited source, not an annotation or inferred value."""
    symbol = endpoint.symbol
    if (
        endpoint.status != "PRESENT"
        or symbol is None
        or symbol.kind != "attribute"
        or symbol.concerns
        or any(issue.code == "DYNAMIC_NAMESPACE" for issue in endpoint.issues)
    ):
        return False
    for citation in endpoint.evidence:
        if citation.reference.role == "definition":
            try:
                (statement,) = ast.parse(dedent(citation.quote)).body
            except (ValueError, SyntaxError, RecursionError):
                return False
            return isinstance(statement, ast.Assign | ast.AnnAssign) and isinstance(
                statement.value, ast.Constant | ast.Dict | ast.List | ast.Set | ast.Tuple
            )
    return False


def _in_scope(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _endpoint(
    db: sqlite3.Connection,
    package: str,
    pin: str,
    name: str,
    inventories: dict[Binding, ApiInventory | None] | None = None,
) -> Endpoint:
    resolved = resolve_version(package, pin, None)
    if resolved.target is None:
        diagnostics = (resolved.diagnostic,) if resolved.diagnostic else ()
        return Endpoint(pin, None, "UNAVAILABLE", "unavailable", diagnostics=diagnostics)
    binding = lookup_version(db, resolved.target.package, resolved.target.version)
    if binding is None:
        return Endpoint(
            pin,
            None,
            "UNAVAILABLE",
            "unavailable",
            diagnostics=(
                Diagnostic("VERSION_UNAVAILABLE", "this exact version has no indexed binding"),
            ),
        )
    scope = logical_scope(binding)
    try:
        if inventories is not None and binding in inventories:
            info = inventories[binding]
        else:
            info = get_inventory(db, binding)
            if info is not None and info.analyzer == ANALYZER:
                check_inventory(db, binding, info)
            if inventories is not None:
                inventories[binding] = info
        if info is None:
            return Endpoint(
                pin,
                scope,
                "UNAVAILABLE",
                "unavailable",
                diagnostics=(
                    Diagnostic(
                        "API_SNAPSHOT_UNAVAILABLE", "build the API snapshot for this exact version"
                    ),
                ),
            )
        if info.analyzer != ANALYZER:
            return Endpoint(
                pin,
                scope,
                "UNKNOWN",
                "incompatible",
                info.import_package,
                info.analyzer,
                diagnostics=(
                    Diagnostic("ANALYZER_INCOMPATIBLE", "API snapshot uses a different analyzer"),
                ),
            )
        if not _in_scope(name, info.import_package):
            return Endpoint(
                pin,
                scope,
                "UNKNOWN",
                info.completeness,
                info.import_package,
                info.analyzer,
                diagnostics=(
                    Diagnostic(
                        "SYMBOL_OUTSIDE_IMPORT_ROOT", "symbol is outside the indexed import package"
                    ),
                ),
            )
        symbol = get_symbol(db, binding, name)
        relevant = tuple(issue for issue in info.issues if _in_scope(name, issue.scope))
        diagnostic = tuple(Diagnostic(issue.code, issue.scope) for issue in relevant)
        common = (info.completeness, info.import_package, info.analyzer)
        if symbol is not None:
            evidence = citations(db, binding, info, symbol)
            more = tuple(
                Diagnostic(code, name)
                for code in symbol.concerns
                if code not in {issue.code for issue in relevant}
            )
            return Endpoint(
                pin,
                scope,
                "UNKNOWN" if symbol.kind == "unknown" else "PRESENT",
                *common,
                symbol,
                evidence,
                diagnostic + more,
                relevant,
            )
        if relevant:
            return Endpoint(pin, scope, "UNKNOWN", *common, diagnostics=diagnostic, issues=relevant)
        return Endpoint(
            pin,
            scope,
            "ABSENT",
            *common,
            absence_basis="no public declaration in the verified static inventory of this scope",
        )
    except (RefboundError, UnicodeError, ValueError, TypeError, sqlite3.Error) as error:
        return Endpoint(
            pin,
            scope,
            "UNKNOWN",
            "invalid",
            diagnostics=(Diagnostic("API_PROVENANCE_INVALID", str(error)[:400]),),
        )


def _griffe_hints(old: tuple[Parameter, ...], new: tuple[Parameter, ...]) -> set[tuple[str, str]]:
    """Use Griffe's compatibility API on isolated declared call shapes."""

    def module(params: tuple[Parameter, ...]) -> griffe.Module:
        result = griffe.Module("comparison")
        func = griffe.Function(
            "signature",
            parameters=griffe.Parameters(
                *(
                    griffe.Parameter(
                        param.name,
                        kind=griffe.ParameterKind[param.kind],
                        default=param.default if not param.required else None,
                        annotation=param.annotation,
                    )
                    for param in params
                )
            ),
        )
        result.set_member("signature", func)
        return result

    return {
        (finding.kind.name, param.name)
        for finding in griffe.find_breaking_changes(module(old), module(new))
        if isinstance(
            param := finding.old_value if finding.old_value is not None else finding.new_value,
            griffe.Parameter,
        )
    }


def _parameters(name: str, old: tuple[Parameter, ...], new: tuple[Parameter, ...]) -> list[Change]:
    before, after = ({p.name: p for p in params} for params in (old, new))
    old_positions = [p.name for p in old if p.kind in _POS]
    new_positions = [p.name for p in new if p.kind in _POS]
    have_args = any(p.kind == "var_positional" for p in new)
    have_kwargs = any(p.kind == "var_keyword" for p in new)
    hints = _griffe_hints(old, new)
    changes = []
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        subject = f"{name}.{key}"
        observed = {kind for kind, parameter in hints if parameter == key}
        if a is None and b is not None:
            impact = "BREAKING" if b.required else "NON_BREAKING"
            basis = (
                "previous callers may omit the newly required argument"
                if b.required
                else ("the added parameter is optional for existing callers")
            )
            if (
                not b.required
                and b.kind in _POS
                and (new_positions.index(key) < len(old_positions) or have_args)
            ):
                impact, basis = (
                    "POTENTIALLY_BREAKING",
                    "positional or variadic argument binding may change",
                )
            changes.append(Change("PARAMETER_ADDED", impact, subject, None, b.kind, basis))
            continue
        if b is None and a is not None:
            loses_keyword = (a.kind in _KEY or a.kind == "var_keyword") and not have_kwargs
            loses_position = not have_args and (
                a.kind == "var_positional"
                or (a.kind in _POS and len(old_positions) > len(new_positions))
            )
            impact = "BREAKING" if loses_keyword or loses_position else "POTENTIALLY_BREAKING"
            if loses_keyword:
                basis = "formerly accepted keywords no longer bind"
            elif loses_position:
                basis = "formerly accepted positional arity no longer binds"
            else:
                basis = (
                    "the declaration disappeared, but another slot or variadic arguments "
                    "may accept the call"
                )
            changes.append(Change("PARAMETER_REMOVED", impact, subject, a.kind, None, basis))
            continue
        assert a is not None and b is not None
        if not a.required and b.required:
            changes.append(
                Change(
                    "PARAMETER_REQUIRED",
                    "BREAKING",
                    subject,
                    "optional",
                    "required",
                    "an existing call may omit the parameter",
                )
            )
        if a.kind != b.kind:
            old_position = a.kind in _POS or a.kind == "var_positional"
            old_keyword = a.kind in _KEY or a.kind == "var_keyword"
            positional = b.kind in _POS or b.kind == "var_positional"
            keyword = b.kind in _KEY or b.kind == "var_keyword"
            loses_position = old_position and not positional
            loses_keyword = old_keyword and not keyword
            # A keyword caught by **kwargs cannot fill a required positional-only
            # slot. Conversely, widening a parameter can make a previously
            # legal positional argument plus keyword bind the same slot twice.
            duplicate = b.kind == "positional_or_keyword" and (
                (a.kind == "positional_only" and any(p.kind == "var_keyword" for p in old))
                or (a.kind == "keyword_only" and any(p.kind == "var_positional" for p in old))
            )
            rejected = (
                duplicate
                or (loses_keyword and (not have_kwargs or b.required))
                or (
                    loses_position
                    and (
                        b.required
                        or (
                            not have_args
                            and (
                                a.kind == "var_positional"
                                or len(old_positions) > len(new_positions)
                            )
                        )
                    )
                )
            )
            if rejected:
                impact, basis = "BREAKING", "a previously supported argument form no longer binds"
            elif loses_position or loses_keyword or observed or a.kind in _VAR or b.kind in _VAR:
                impact, basis = "POTENTIALLY_BREAKING", "argument routing or binding may change"
            else:
                impact, basis = "NON_BREAKING", "the existing argument forms remain available"
            changes.append(Change("PARAMETER_KIND_CHANGED", impact, subject, a.kind, b.kind, basis))
        if a.kind in _POS and b.kind in _POS:
            i, j = old_positions.index(key), new_positions.index(key)
            if i != j:
                changes.append(
                    Change(
                        "PARAMETER_ORDER_CHANGED",
                        "POTENTIALLY_BREAKING",
                        subject,
                        str(i + 1),
                        str(j + 1),
                        "existing positional arguments may bind to different names",
                    )
                )
        if (
            a.default != b.default
            and not a.required
            and not b.required
            and not {a.kind, b.kind} & _VAR
        ):
            changes.append(
                Change(
                    "DEFAULT_CHANGED",
                    "POTENTIALLY_BREAKING",
                    subject,
                    a.default,
                    b.default,
                    "the default expression changed; evaluated values and effects are unknown",
                )
            )
        if a.annotation != b.annotation:
            changes.append(
                Change(
                    "ANNOTATION_CHANGED",
                    "POTENTIALLY_BREAKING",
                    subject,
                    a.annotation,
                    b.annotation,
                    "the declared annotation changed; type compatibility is unproven",
                )
            )
    return changes


def structural_changes(name: str, before: Endpoint, after: Endpoint) -> tuple[Change, ...]:
    if {before.status, after.status} & {"UNKNOWN", "UNAVAILABLE"}:
        return (
            Change("UNKNOWN", "UNKNOWN", name, basis="one or both static endpoints are unresolved"),
        )
    if before.status == "ABSENT" and after.status == "PRESENT":
        return (Change("SYMBOL_ADDED", "NON_BREAKING", name, basis=before.absence_basis or ""),)
    if before.status == "PRESENT" and after.status == "ABSENT":
        return (Change("SYMBOL_REMOVED", "BREAKING", name, basis=after.absence_basis or ""),)
    if before.status == after.status == "ABSENT":
        return (
            Change(
                "UNCHANGED",
                "NON_BREAKING",
                name,
                basis="absent from both observed public inventories",
            ),
        )
    a, b = before.symbol, after.symbol
    assert a is not None and b is not None
    changes = []
    if a.kind != b.kind:
        lost_callability = (
            a.kind in {"class", "function", "method", "constructor"}
            and a.parameters is not None
            and not a.concerns
            and known_noncallable(after)
        )
        changes.append(
            Change(
                "SYMBOL_KIND_CHANGED",
                "BREAKING" if lost_callability else "POTENTIALLY_BREAKING",
                name,
                a.kind,
                b.kind,
                "a callable declaration was replaced by a noncallable literal"
                if lost_callability
                else "the public declaration has a different structural kind",
            )
        )
    elif a.kind in {"class", "function", "method", "constructor"}:
        if a.calling != b.calling and a.calling is not None and b.calling is not None:
            changes.append(
                Change(
                    "SYMBOL_KIND_CHANGED",
                    "POTENTIALLY_BREAKING",
                    name,
                    a.calling,
                    b.calling,
                    "callable binding or async convention changed",
                )
            )
        if a.parameters is None or b.parameters is None:
            changes.append(
                Change(
                    "UNKNOWN",
                    "UNKNOWN",
                    name,
                    basis="at least one callable signature is unresolved",
                )
            )
        else:
            changes.extend(_parameters(name, a.parameters, b.parameters))
            if a.returns != b.returns:
                changes.append(
                    Change(
                        "ANNOTATION_CHANGED",
                        "POTENTIALLY_BREAKING",
                        name + ".return",
                        a.returns,
                        b.returns,
                        "the return annotation changed; type compatibility is unproven",
                    )
                )
    elif a.kind in {"attribute", "property"}:
        if a.annotation != b.annotation:
            changes.append(
                Change(
                    "ANNOTATION_CHANGED",
                    "POTENTIALLY_BREAKING",
                    name,
                    a.annotation,
                    b.annotation,
                    "the declared annotation changed; type compatibility is unproven",
                )
            )
    if a.kind == b.kind and a.kind not in {
        "module",
        "attribute",
        "property",
        "class",
        "function",
        "method",
        "constructor",
    }:
        changes.append(
            Change(
                "UNKNOWN",
                "UNKNOWN",
                name,
                basis="this declaration kind has no supported shape comparison",
            )
        )
    if (
        a.alias_target != b.alias_target
        and a.alias_target is not None
        and b.alias_target is not None
    ):
        changes.append(
            Change(
                "UNKNOWN",
                "UNKNOWN",
                name,
                a.alias_target,
                b.alias_target,
                "the export target moved; the runtime effects of the change are unproven",
            )
        )
    if any(c.reference.role == "deprecation" for c in after.evidence):
        changes.append(
            Change(
                "DEPRECATED",
                "POTENTIALLY_BREAKING",
                name,
                basis="target source explicitly marks deprecation",
            )
        )
    return tuple(changes) or (
        Change(
            "UNCHANGED",
            "NON_BREAKING",
            name,
            basis="no change within the supported structural scope",
        ),
    )


def _module_bytes(db: sqlite3.Connection, endpoint: Endpoint) -> bytes:
    for item in endpoint.evidence:
        ref = item.reference
        if ref.role != "definition":
            continue
        binding = lookup_version(db, ref.package, ref.version)
        if binding is None or binding.commit != ref.commit:
            raise RefboundError("annotation source binding changed")
        row = db.execute(
            "SELECT original FROM api_files WHERE snapshot_id=? AND package=? AND path=?",
            (binding.snapshot_id, ref.package, ref.source_path),
        ).fetchone()
        if not row:
            raise RefboundError("missing annotation source")
        data: bytes = row[0]
        _verify_blob(ref.commit, ref.blob_oid, ref.source_sha256, data)
        return data
    return b""


def _compare_declarations(
    db: sqlite3.Connection, name: str, before: Endpoint, after: Endpoint
) -> tuple[Change, ...]:
    changes = structural_changes(name, before, after)
    if not any(
        c.label == "ANNOTATION_CHANGED" and c.before and c.after and "|" in c.before + c.after
        for c in changes
    ):
        return changes
    # Constructors may have signatures in a different defining module.
    if any(
        any(e.reference.role == "signature" for e in side.evidence)
        or not any(e.reference.role == "definition" for e in side.evidence)
        for side in (before, after)
    ):
        return changes
    old, new = _module_bytes(db, before), _module_bytes(db, after)
    return tuple(
        c
        for c in changes
        if not (
            c.label == "ANNOTATION_CHANGED"
            and c.before
            and c.after
            and optional_equivalent(c.before, c.after, old, new)
        )
    ) or (
        Change(
            "UNCHANGED",
            "NON_BREAKING",
            name,
            basis="equivalent optional type notation in static declarations",
        ),
    )


def compare(database: Path, package: str, old: str, new: str, symbol: str) -> Comparison:
    return compare_many(database, package, old, new, (symbol,))[0]


def declaration(database: Path, binding: Binding, symbol: str) -> Endpoint:
    """Use the comparison reader, including its integrity and uncertainty checks."""
    name = import_name(symbol)
    with connection(database) as db, transaction(db):
        schema_version(db)
        side = _endpoint(db, binding.package, binding.version, name)
        # The managed selection may have been replaced before opening this reader.
        if side.scope != logical_scope(binding):
            raise RefboundError("API snapshot changed. Check the exact version with refbound pins")
        return side


def compare_many(
    database: Path, package: str, old: str, new: str, symbols: tuple[str, ...]
) -> list[Comparison]:
    """Read all endpoints from one committed SQLite snapshot."""
    names = [import_name(symbol) for symbol in symbols]
    inventories: dict[Binding, ApiInventory | None] = {}
    reports = []
    with connection(database) as db, transaction(db):
        version = schema_version(db)
        for name in names:
            before, after = (_endpoint(db, package, pin, name, inventories) for pin in (old, new))
            changes = _compare_declarations(db, name, before, after)
            reports.append(Comparison(1, version, package, name, before, after, changes))
    return reports
