"""Evaluate written Python call shapes against exact, cited static APIs."""

import ast
import io
import re
import sqlite3
import tokenize
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from inspect import Parameter as InspectParameter
from inspect import Signature
from pathlib import Path
from textwrap import dedent

from refbound.api_compare import Endpoint, _endpoint
from refbound.api_store import ApiInventory, ApiScope, get_inventory, logical_scope
from refbound.api_types import ANALYZER, import_name
from refbound.caller import CallSite, scan_calls
from refbound.database import connection, schema_version, transaction
from refbound.inputs import InputError, RefboundError, exact_version
from refbound.store import Binding, lookup_version

_ARGUMENT = object()
_DB_STEPS = 30_000
_QUOTE_BUDGET = 1 << 20


@dataclass(frozen=True)
class CallFinding:
    call: CallSite
    verdict: str
    before: str
    after: str
    reason: str


@dataclass(frozen=True)
class Declarations:
    symbol: str
    before: Endpoint
    after: Endpoint


@dataclass(frozen=True)
class CallReport:
    schema_version: int
    database_schema_version: int
    source_sha256: str
    scope_from: ApiScope | None
    scope_to: ApiScope | None
    verdict: str
    findings: tuple[CallFinding, ...]
    declarations: tuple[Declarations, ...]


def _declaration_header(quote: str) -> ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef:
    # Older inventories can cite only the first physical line of the body.
    # Stop at the header colon, ignoring colons inside type and default expressions.
    text = dedent(quote)
    lines = text.splitlines(keepends=True)
    depth = 0
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type != tokenize.OP:
            continue
        if token.string in "([{":
            depth += 1
        elif token.string in ")]}":
            depth -= 1
        elif token.string == ":" and depth == 0:
            row, column = token.end
            header = "".join(lines[: row - 1]) + lines[row - 1][:column]
            body = ast.parse(header + "\n    pass\n").body
            if len(body) == 1 and isinstance(
                body[0], ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
            ):
                return body[0]
            break
    raise ValueError("unresolved declaration")


def _signature(endpoint: Endpoint) -> tuple[Signature, bool]:
    symbol = endpoint.symbol
    assert symbol is not None
    constructor = symbol.kind == "class" and symbol.calling is not None
    role = "signature" if constructor else "definition"
    quotes = [item.quote for item in endpoint.evidence if item.reference.role == role]
    if len(quotes) != 1:
        raise ValueError("missing unique callable declaration")
    declaration = _declaration_header(quotes[0])
    if declaration.decorator_list:
        raise ValueError("decorated callable")
    if isinstance(declaration, ast.ClassDef):
        if symbol.kind != "class" or constructor or declaration.bases or declaration.keywords:
            raise ValueError("unknown constructor")
        return Signature(), False
    if constructor and (declaration.name != "__init__" or symbol.calling != "instance"):
        raise ValueError("unknown receiver")
    args = declaration.args
    positional = [*args.posonlyargs, *args.args]
    default_start = len(positional) - len(args.defaults)
    parameters = [
        InspectParameter(
            arg.arg,
            InspectParameter.POSITIONAL_ONLY
            if i < len(args.posonlyargs)
            else InspectParameter.POSITIONAL_OR_KEYWORD,
            default=_ARGUMENT if i >= default_start else InspectParameter.empty,
        )
        for i, arg in enumerate(positional)
    ]
    if args.vararg is not None:
        parameters.append(InspectParameter(args.vararg.arg, InspectParameter.VAR_POSITIONAL))
    parameters.extend(
        InspectParameter(
            arg.arg,
            InspectParameter.KEYWORD_ONLY,
            default=_ARGUMENT if value is not None else InspectParameter.empty,
        )
        for arg, value in zip(args.kwonlyargs, args.kw_defaults, strict=True)
    )
    if args.kwarg is not None:
        parameters.append(InspectParameter(args.kwarg.arg, InspectParameter.VAR_KEYWORD))
    if constructor and any(
        item.name.startswith("__") and not item.name.endswith("__") for item in parameters
    ):
        raise ValueError("constructor uses class-private parameter names")
    return Signature(parameters), constructor


def _binding(endpoint: Endpoint, call: CallSite) -> tuple[str, str]:
    symbol = endpoint.symbol
    if endpoint.status == "ABSENT":
        return "absent", "no-public-declaration"
    if (
        endpoint.status != "PRESENT"
        or symbol is None
        or symbol.parameters is None
        or symbol.concerns
        or symbol.kind not in {"function", "class"}
        or not endpoint.evidence
    ):
        return "unknown", "declaration-not-a-resolved-callable"
    try:
        signature, implicit = _signature(endpoint)
    except (SyntaxError, tokenize.TokenError, TypeError, ValueError, RecursionError):
        return "unknown", "invalid-observed-signature"
    params = signature.parameters.values()
    # Python lets **kwargs carry the spelling of a positional-only argument
    # even when that positional-only parameter uses its declared default.
    keyword_values = dict.fromkeys(call.keywords, _ARGUMENT)
    if any(p.kind == InspectParameter.VAR_KEYWORD for p in params):
        for param in params:
            if param.kind == InspectParameter.POSITIONAL_ONLY:
                keyword_values.pop(param.name, None)
    try:
        signature.bind(*([_ARGUMENT] * (call.positional + int(implicit))), **keyword_values)
    except TypeError as error:
        return "rejects", str(error)
    return "binds", "written-argument-shape-binds"


def _finding(
    call: CallSite, before: Endpoint, after: Endpoint, *, same_repository: bool
) -> CallFinding:
    if call.uncertainty:
        return CallFinding(call, "unknown", "unknown", "unknown", call.uncertainty)
    if not same_repository:
        return CallFinding(call, "unknown", "unknown", "unknown", "incompatible-repository-scopes")
    first, why_first = _binding(before, call)
    second, why_second = _binding(after, call)
    if first == "binds" and second in {"rejects", "absent"}:
        return CallFinding(call, "breaking", first, second, why_second)
    if first in {"rejects", "absent"}:
        return CallFinding(call, "baseline-rejects", first, second, why_first)
    if first == second == "binds":
        return CallFinding(call, "binds-both", first, second, why_second)
    return CallFinding(call, "unknown", first, second, why_second)


def check_calls(
    database: Path,
    package: str,
    old: str,
    new: str,
    import_package: str,
    source: bytes,
    *,
    old_commit: str | None = None,
    new_commit: str | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> CallReport:
    return check_call_sites(
        database,
        package,
        old,
        new,
        import_package,
        scan_calls(source, import_package),
        sha256(source).hexdigest(),
        old_commit=old_commit,
        new_commit=new_commit,
        cancelled=cancelled,
    )


def check_call_sites(
    database: Path,
    package: str,
    old: str,
    new: str,
    import_package: str,
    calls: tuple[CallSite, ...],
    source_sha256: str,
    *,
    old_commit: str | None = None,
    new_commit: str | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> CallReport:
    left = exact_version(package, old)
    right = exact_version(package, new)
    if left.version_key == right.version_key:
        raise InputError("provide two distinct versions")
    root = import_name(import_package)
    if any(
        pin is not None and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", pin) is None
        for pin in (old_commit, new_commit)
    ):
        raise InputError("expected full lowercase Git commit IDs")
    names = sorted({call.symbol for call in calls if call.uncertainty is None})
    if len(names) > 64:
        raise InputError("call check supports at most 64 distinct direct symbols")
    endpoints: dict[str, Declarations] = {}
    remaining = _DB_STEPS

    def budget() -> int:
        nonlocal remaining
        remaining -= 1
        return int(remaining <= 0 or (cancelled is not None and cancelled()))

    with connection(database) as db, transaction(db):
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * 1024 * 1024)
        db.set_progress_handler(budget, 1000)
        version = schema_version(db)
        a = lookup_version(db, package, old)
        b = lookup_version(db, package, new)
        for binding, pin in ((a, old_commit), (b, new_commit)):
            if pin is not None and (binding is None or binding.commit != pin):
                raise RefboundError("the supplied commit disagrees with the exact version binding")
        scopes = (logical_scope(a) if a else None, logical_scope(b) if b else None)
        old_info = get_inventory(db, a) if a is not None and version >= 2 else None
        new_info = get_inventory(db, b) if b is not None and version >= 2 else None
        compatible = bool(
            a is not None
            and b is not None
            and a.repository == b.repository
            and old_info is not None
            and new_info is not None
            and old_info.analyzer == new_info.analyzer == ANALYZER
            and old_info.import_package == new_info.import_package == root
        )
        cache: dict[Binding, ApiInventory | None] = {}
        quote_bytes = 0
        for name in names:
            if cancelled is not None and cancelled():
                raise RefboundError("call check was interrupted")
            before = _endpoint(db, package, old, name, cache)
            after = _endpoint(db, package, new, name, cache)
            if any(endpoint.completeness == "invalid" for endpoint in (before, after)):
                raise RefboundError("one static API catalogue failed validation")
            quote_bytes += sum(
                len(citation.quote.encode("utf-8"))
                for endpoint in (before, after)
                for citation in endpoint.evidence
            )
            if quote_bytes > _QUOTE_BUDGET:
                raise RefboundError("declaration citations exceed 1 MiB; check a smaller call file")
            endpoints[name] = Declarations(name, before, after)
    findings = tuple(
        CallFinding(call, "unknown", "unknown", "unknown", call.uncertainty)
        if call.uncertainty is not None
        else _finding(
            call,
            endpoints[call.symbol].before,
            endpoints[call.symbol].after,
            same_repository=compatible,
        )
        for call in calls
    )
    verdict = (
        "breaking"
        if any(item.verdict == "breaking" for item in findings)
        else "binds-both"
        if findings and all(item.verdict == "binds-both" for item in findings)
        else "inconclusive"
    )
    return CallReport(
        1,
        version,
        source_sha256,
        *scopes,
        verdict,
        findings,
        tuple(endpoints.values()),
    )
