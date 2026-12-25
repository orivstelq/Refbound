"""Extract bounded direct call forms from Python source without loading the caller."""

import ast
import codecs
import io
import tokenize
import warnings
from dataclasses import dataclass, field

from refbound.api_types import import_name
from refbound.inputs import InputError

MAX_CALLER_BYTES = 128 * 1024
MAX_CALLS = 1024
MAX_NODES = 20_000
MAX_DEPTH = 80


@dataclass(frozen=True)
class CallSite:
    symbol: str
    line: int
    column: int  # One-based byte column in the supplied UTF-8 file.
    positional: int
    keywords: tuple[str, ...]
    uncertainty: str | None
    receiver: str | None = None  # Inline construction only, e.g. Client().send()


@dataclass(frozen=True, order=True)
class PackageImport:
    line: int
    column: int
    alias: str
    target: str
    module_level: bool


@dataclass(eq=False)
class _Scope:
    parent: "_Scope | None"
    bound: set[str] = field(default_factory=set)
    comprehension: bool = False
    class_scope: bool = False


def _dotted(node: ast.expr) -> tuple[str, ...]:
    attributes: list[str] = []
    while isinstance(node, ast.Attribute):
        attributes.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ()
    return (node.id, *reversed(attributes))


def _parse(source: bytes) -> tuple[ast.Module, int]:
    if not isinstance(source, bytes) or len(source) > MAX_CALLER_BYTES:
        raise InputError(f"caller source must be at most {MAX_CALLER_BYTES} bytes")
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(source).readline)
        if codecs.lookup(encoding).name not in {"utf-8", "utf-8-sig"}:
            raise InputError("caller source must use UTF-8")
        text = source.decode("utf-8-sig")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(text, mode="exec", feature_version=(3, 12))
    except (SyntaxError, UnicodeError, ValueError, LookupError, RecursionError) as error:
        raise InputError("invalid Python 3.12 caller source") from error

    stack: list[tuple[ast.AST, int]] = [(tree, 0)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise InputError("caller syntax tree exceeds scan limits")
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    # Parsing creates an AST even for invalid scope constructs, such as a
    # return outside a function. Only compile after validating the tree budget.
    # Do not execute or retain the code object.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            compile(tree, "<caller>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError, OverflowError, RecursionError) as error:
        raise InputError("invalid Python 3.12 caller source") from error
    return tree, 3 if source.startswith(codecs.BOM_UTF8) else 0


def scan_calls(source: bytes, import_package: str) -> tuple[CallSite, ...]:
    return scan_source(source, import_package)[0]


def scan_source(
    source: bytes, import_package: str
) -> tuple[tuple[CallSite, ...], tuple[PackageImport, ...]]:
    """Find direct calls rooted in explicit absolute imports of the requested package.

    Candidate imports outside the module's unconditional statement list can identify
    a possible symbol but cannot prove a binding. For immediate instance access,
    record the factory's import path for independent static verification.
    Argument expressions are never evaluated or retained.
    """
    package = import_name(import_package)
    tree, bom = _parse(source)
    direct = set(tree.body)
    module = _Scope(None)
    candidates: dict[str, set[str]] = {}
    package_imports: list[PackageImport] = []
    imports: dict[str, list[tuple[str, int, int]]] = {}
    calls: list[tuple[ast.Call, tuple[str, ...], _Scope, str | None]] = []
    mutations: set[str] = set()
    alias_edges: dict[str, set[str]] = {}
    dynamic_namespace = False

    def record_import(alias: str, target: str, node: ast.Import | ast.ImportFrom) -> None:
        if target == package or target.startswith(package + "."):
            candidates.setdefault(alias, set()).add(target)
            if node in direct:
                imports.setdefault(alias, []).append((target, node.lineno, node.col_offset))

    stack: list[tuple[ast.AST, _Scope]] = [(tree, module)]
    while stack:
        node, scope = stack.pop()
        if isinstance(node, ast.Import | ast.ImportFrom):
            for item in node.names:
                if item.name == "*":
                    dynamic_namespace = True
                    if (
                        isinstance(node, ast.ImportFrom)
                        and not node.level
                        and node.module
                        and (node.module == package or node.module.startswith(package + "."))
                    ):
                        package_imports.append(
                            PackageImport(
                                node.lineno,
                                node.col_offset + 1 + (bom if node.lineno == 1 else 0),
                                "*",
                                f"{node.module}.*",
                                node in direct,
                            )
                        )
                    continue
                alias = item.asname or item.name.split(".")[0]
                if isinstance(node, ast.Import):
                    target = item.name if item.asname else alias
                    absolute = item.name == package or item.name.startswith(package + ".")
                    if absolute and not item.asname and "." in package:
                        # An import of p.q binds p. Recheck the completed call path below.
                        candidates.setdefault(alias, set()).add(alias)
                        if node in direct:
                            imports.setdefault(alias, []).append(
                                (alias, node.lineno, node.col_offset)
                            )
                    elif absolute:
                        record_import(alias, target, node)
                else:
                    target = ".".join(filter(None, (node.module, item.name)))
                    absolute = not node.level and (
                        target == package or target.startswith(package + ".")
                    )
                    if absolute:
                        record_import(alias, target, node)
                if not absolute or node not in direct:
                    scope.bound.add(alias)
                if absolute:
                    package_imports.append(
                        PackageImport(
                            node.lineno,
                            node.col_offset + 1 + (bom if node.lineno == 1 else 0),
                            alias,
                            item.name if isinstance(node, ast.Import) else target,
                            node in direct,
                        )
                    )
        elif isinstance(node, ast.Global | ast.Nonlocal):
            # A nested writer can alter the binding observed by another scope.
            module.bound.update(node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            scope.bound.add(node.id)
        elif isinstance(node, ast.arg):
            scope.bound.add(node.arg)
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar):
            if node.name:
                scope.bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            scope.bound.add(node.rest)
        elif isinstance(node, ast.TypeVar | ast.ParamSpec | ast.TypeVarTuple):
            scope.bound.add(node.name)
        elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            outer = scope
            while outer.comprehension and outer.parent is not None:
                outer = outer.parent
            outer.bound.add(node.target.id)
        elif isinstance(node, ast.Attribute | ast.Subscript) and isinstance(
            node.ctx, ast.Store | ast.Del
        ):
            target_node = node.value
            while isinstance(target_node, ast.Subscript):
                target_node = target_node.value
            target_path = _dotted(target_node)
            if target_path:
                mutations.add(target_path[0])
        elif isinstance(node, ast.Call):
            path = _dotted(node.func)
            member = None
            if not path and isinstance(node.func, ast.Attribute | ast.Call):
                base = node.func.value if isinstance(node.func, ast.Attribute) else node.func
                if isinstance(base, ast.Call):
                    path = _dotted(base.func)
                    member = node.func.attr if isinstance(node.func, ast.Attribute) else "__call__"
            if path:
                calls.append((node, path, scope, member))
                if "__dict__" in path and path[-1] in {
                    "update",
                    "clear",
                    "pop",
                    "popitem",
                    "setdefault",
                    "__setitem__",
                    "__delitem__",
                }:
                    mutations.add(path[0])
                if path[-1] in {"exec", "eval", "globals", "locals", "vars"}:
                    dynamic_namespace = True
                if path[-1] in {"setattr", "delattr"} and node.args:
                    obj = _dotted(node.args[0])
                    if obj:
                        mutations.add(obj[0])
        # An assignment alias is never a proven call target. It can still
        # mutate the same module through explicit attribute or dictionary writes.
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.NamedExpr) and isinstance(
            node.value, ast.Name | ast.Attribute
        ):
            origin = _dotted(node.value)
            if origin:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                alias_edges.setdefault(origin[0], set()).update(
                    dest.id for dest in targets if isinstance(dest, ast.Name)
                )
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            scope.bound.add(node.name)
            scope = _Scope(scope, class_scope=isinstance(node, ast.ClassDef))
        elif isinstance(node, ast.Lambda):
            scope = _Scope(scope)
        elif isinstance(node, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
            scope = _Scope(scope, comprehension=True)
        stack.extend((child, scope) for child in ast.iter_child_nodes(node))

    result: list[CallSite] = []
    # Different aliases can share the same mutable imported module.
    related = set(candidates)
    pending = list(related)
    while pending:
        for name in alias_edges.get(pending.pop(), set()) - related:
            related.add(name)
            pending.append(name)
    dynamic_namespace = dynamic_namespace or bool(related & mutations)
    for node, path, scope, member in calls:
        root = path[0]
        if root not in candidates:
            continue
        possibilities = candidates[root]
        symbol = ".".join((min(possibilities), *path[1:]))
        reason: str | None = None
        if len(possibilities) > 1:
            symbol, reason = package, "ambiguous-import"
        receiver = symbol if member is not None else None
        if member is not None and reason is None:
            symbol = f"{symbol}.{member}"
        if symbol != package and not symbol.startswith(package + "."):
            continue
        try:
            import_name(symbol)
        except InputError:
            symbol, reason = package, "unsupported-symbol"
        bindings = imports.get(root, [])
        if len(bindings) != 1 or (node.lineno, node.col_offset) <= bindings[0][1:]:
            reason = reason or "unconfirmed-import"
        private_name = any(
            part.startswith("__") and not part.endswith("__") for part in (*path, member or "")
        )
        cursor: _Scope | None = scope
        while cursor is not None:
            if cursor.class_scope and private_name:
                reason = reason or "class-private-name"
            if root in cursor.bound:
                reason = reason or "shadowed-binding"
            cursor = cursor.parent
        if dynamic_namespace:
            reason = reason or "dynamic-namespace"
        named = tuple(kw.arg for kw in node.keywords if kw.arg is not None)
        if any(isinstance(arg, ast.Starred) for arg in node.args) or len(named) != len(
            node.keywords
        ):
            reason = reason or "unpacked-arguments"
        if len(node.args) + len(node.keywords) > 256:
            raise InputError("caller argument count exceeds scan limit")
        result.append(
            CallSite(
                symbol,
                node.lineno,
                node.col_offset + 1 + (bom if node.lineno == 1 else 0),
                len(node.args),
                named,
                reason,
                receiver,
            )
        )
        if len(result) > MAX_CALLS:
            raise InputError("caller has too many candidate calls")
    return tuple(sorted(result, key=lambda c: (c.line, c.column, c.symbol))), tuple(
        sorted(package_imports)
    )
