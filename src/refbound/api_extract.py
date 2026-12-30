"""Isolated Griffe worker. It reads only the prepared source directory."""

import ast
import resource
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

import griffe

from refbound.api_types import (
    GRIFFE_VERSION,
    Analysis,
    Issue,
    Location,
    Parameter,
    Symbol,
    import_name,
    stable_json,
)
from refbound.inputs import InputError

_MAX_SYMBOLS = 20_000
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_GUARDS = (
    ast.If,
    ast.Try,
    ast.TryStar,
    ast.Match,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
)
_KNOWN_DECORATORS = {
    "staticmethod",
    "classmethod",
    "property",
    "builtins.staticmethod",
    "builtins.classmethod",
    "builtins.property",
    "abc.abstractmethod",
    "abc.abstractproperty",
    "typing_extensions.deprecated",
    "warnings.deprecated",
    "typing.overload",
    "typing_extensions.overload",
    "typing.final",
    "typing_extensions.final",
}
_DEPRECATES = {"typing_extensions.deprecated", "warnings.deprecated"}


def _module_name(path: Path) -> str:
    parts = path.with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _bound_names(node: ast.stmt) -> set[str]:
    if isinstance(node, _DEFINITIONS):
        return {node.name}
    if isinstance(node, ast.Import | ast.ImportFrom):
        return {item.asname or item.name.split(".")[0] for item in node.names}
    if isinstance(node, ast.Assign | ast.Delete):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign | ast.AugAssign):
        targets = [node.target]
    else:
        return set()
    return {
        name.id
        for target in targets
        for name in ast.walk(target)
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store | ast.Del)
    }


def _nested_bindings(node: ast.AST) -> set[str]:
    if isinstance(node, ast.stmt):
        direct = _bound_names(node)
        if direct or isinstance(node, _DEFINITIONS):
            return direct
    return set().union(*(_nested_bindings(child) for child in ast.iter_child_nodes(node)))


def _mutations(node: ast.stmt) -> bool:
    if isinstance(node, _DEFINITIONS + (ast.Import, ast.ImportFrom)):
        return False
    for part in ast.walk(node):
        if isinstance(part, ast.Call):
            name = _dotted(part.func)
            if name in {"setattr", "delattr", "exec", "eval"} or name.startswith("__all__."):
                return True
            if name in {"globals", "locals", "vars"} and not (part.args or part.keywords):
                return True
            if isinstance(part.func, ast.Attribute) and isinstance(part.func.value, ast.Call):
                if _dotted(part.func.value.func) in {"globals", "locals", "vars"}:
                    return True
        if isinstance(part, ast.Attribute) and isinstance(part.ctx, ast.Store | ast.Del):
            return True
        if isinstance(part, ast.Subscript) and isinstance(part.ctx, ast.Store | ast.Del):
            if isinstance(part.value, ast.Call) and _dotted(part.value.func) in {
                "globals",
                "locals",
                "vars",
            }:
                return True
    return False


class Inventory:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.issues: set[Issue] = set()
        self.declarations: dict[str, tuple[str, ast.stmt]] = {}
        self.exports: dict[str, frozenset[str]] = {}
        self.file_modules: set[str] = set()
        self.symbols: dict[str, Symbol] = {}
        self.direct_uncertainty: set[str] = set()

    def issue(self, scope: str, code: str, *, direct: bool = False) -> None:
        self.issues.add(Issue(scope, code))
        if direct:
            self.direct_uncertainty.add(scope)

    def parse(self) -> None:
        for source in sorted(self.root.rglob("*")):
            if not source.is_file():
                continue
            relative = source.relative_to(self.root)
            mod = _module_name(relative)
            try:
                import_name(mod)
                parsed = ast.parse(source.read_text(encoding="utf-8-sig"))
            except (InputError, SyntaxError, UnicodeError, ValueError, RecursionError):
                self.issue(mod or relative.parts[0], "UNSUPPORTED_SOURCE", direct=True)
                # This is the disposable copy. The original bytes remain in the parent.
                source.unlink()
                continue
            self.file_modules.add(mod)
            if source.suffix == ".pyi":
                self.issue(mod, "STUB_ONLY_SOURCE")
            self.scan(mod, relative.as_posix(), parsed.body)

    def scan(self, scope: str, path: str, body: list[ast.stmt]) -> None:
        counts: dict[str, int] = {}
        for node in body:
            if isinstance(node, _GUARDS):
                if isinstance(node, ast.If) and _dotted(node.test) in {
                    "TYPE_CHECKING",
                    "typing.TYPE_CHECKING",
                }:
                    bindings = set().union(*(_nested_bindings(item) for item in node.orelse))
                else:
                    bindings = _nested_bindings(node)
                for name in bindings - {"*", "__all__"}:
                    self.issue(f"{scope}.{name}", "CONDITIONAL_DEFINITION", direct=True)
                if bindings & {"*", "__all__"}:
                    self.issue(scope, "CONDITIONAL_EXPORTS")
                if _mutations(node):
                    self.issue(scope, "DYNAMIC_NAMESPACE")
                continue
            names = _bound_names(node)
            if (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and any(
                    _dotted(decorator) in {f"{node.name}.setter", f"{node.name}.deleter"}
                    for decorator in node.decorator_list
                )
                and f"{scope}.{node.name}" in self.declarations
            ):
                # Keep the property getter as the source of the declaration.
                continue
            for name in names:
                counts[name] = counts.get(name, 0) + 1
                if name not in {"*", "__all__"}:
                    self.declarations[f"{scope}.{name}"] = (path, node)
            if "__all__" in names:
                value = node.value if isinstance(node, ast.Assign | ast.AnnAssign) else None
                if isinstance(value, ast.List | ast.Tuple) and all(
                    isinstance(item, ast.Constant) and isinstance(item.value, str)
                    for item in value.elts
                ):
                    self.exports[scope] = frozenset(
                        item.value
                        for item in value.elts
                        if isinstance(item, ast.Constant) and isinstance(item.value, str)
                    )
                else:
                    self.exports.pop(scope, None)
                    self.issue(scope, "DYNAMIC_EXPORTS")
            if isinstance(node, ast.ClassDef):
                self.scan(f"{scope}.{node.name}", path, node.body)
            if names & {"__getattr__", "__getattribute__"} or _mutations(node):
                self.issue(scope, "DYNAMIC_NAMESPACE")
            if isinstance(node, ast.Delete):
                for name in names:
                    self.issue(f"{scope}.{name}", "RUNTIME_DELETION", direct=True)
        for name, count in counts.items():
            if count > 1 and name not in {"*", "__all__"}:
                self.issue(f"{scope}.{name}", "MULTIPLE_DECLARATIONS", direct=True)

    def location(self, obj: griffe.Object, role: str) -> Location | None:
        decl = self.declarations.get(obj.path)
        if decl:
            path, node = decl
            end = node.end_lineno or node.lineno
            start = node.lineno
            if isinstance(node, _DEFINITIONS):
                # Include the first body line so multiline and inline headers are complete.
                end = node.body[0].lineno
                start = node.decorator_list[0].lineno if node.decorator_list else start
            return Location(role, path, start, end)
        filepath = obj.filepath
        if isinstance(filepath, Path):
            relative = filepath.relative_to(self.root).as_posix()
            if obj.is_module:
                return Location(role, relative, 1, 1) if filepath.stat().st_size else None
            if obj.lineno is not None:
                return Location(role, relative, obj.lineno, obj.endlineno or obj.lineno)
        return None

    def export_location(self, member: griffe.Alias) -> Location | None:
        parent = member.parent
        if parent is None or member.alias_lineno is None:
            return None
        path = parent.filepath
        if isinstance(path, Path):
            return Location(
                "export",
                path.relative_to(self.root).as_posix(),
                member.alias_lineno,
                member.alias_endlineno or member.alias_lineno,
            )
        return None

    def deprecation(self, obj: griffe.Object) -> Location | None:
        for decorator in getattr(obj, "decorators", ()):
            target = decorator.value
            if isinstance(target, str):
                continue
            if target.canonical_path.split("(", 1)[0] in _DEPRECATES:
                path = obj.filepath
                if isinstance(path, Path):
                    return Location(
                        "deprecation",
                        path.relative_to(self.root).as_posix(),
                        decorator.lineno,
                        decorator.endlineno or decorator.lineno,
                    )
        doc = obj.docstring
        if doc is not None and any(
            line.lstrip().startswith((".. deprecated::", "Deprecated:"))
            for line in doc.value.splitlines()
        ):
            path = obj.filepath
            if isinstance(path, Path) and doc.lineno is not None:
                return Location(
                    "deprecation",
                    path.relative_to(self.root).as_posix(),
                    doc.lineno,
                    doc.endlineno or doc.lineno,
                )
        return None

    def signature(
        self, obj: griffe.Function
    ) -> tuple[tuple[Parameter, ...] | None, str | None, tuple[str, ...]]:
        if obj.path in self.direct_uncertainty or len(obj.parameters) > 256:
            return None, None, ("UNRESOLVED_SIGNATURE",)
        if obj.overloads:
            return None, None, ("OVERLOADED_SIGNATURE",)
        calling = "function"
        if obj.parent is not None and obj.parent.is_class:
            calling = "instance"
        for decorator in obj.decorators:
            value = decorator.value
            name = value if isinstance(value, str) else value.canonical_path.split("(", 1)[0]
            if name not in _KNOWN_DECORATORS:
                return None, None, ("UNKNOWN_DECORATOR",)
            if name in {"staticmethod", "builtins.staticmethod"}:
                calling = "static"
            if name in {"classmethod", "builtins.classmethod"}:
                calling = "class"
        params = tuple(
            Parameter(
                param.name,
                param.kind.name if param.kind is not None else "unknown",
                param.required
                and param.kind
                not in {
                    griffe.ParameterKind.var_positional,
                    griffe.ParameterKind.var_keyword,
                },
                str(param.default) if param.default is not None else None,
                str(param.annotation) if param.annotation is not None else None,
            )
            for param in obj.parameters
        )
        if (
            calling in {"instance", "class"}
            and params
            and params[0].kind
            in {
                "positional_only",
                "positional_or_keyword",
            }
        ):
            params = params[1:]
        if "async" in obj.labels:
            calling += "-async"
        if any(
            part.kind == "unknown"
            or max(len(part.default or ""), len(part.annotation or "")) > 8192
            for part in params
        ):
            return None, None, ("UNSUPPORTED_PARAMETER",)
        return params, calling, ()

    def symbol(
        self,
        member: griffe.Object | griffe.Alias,
        public_name: str,
        visibility: str,
    ) -> griffe.Object | None:
        locations: list[Location] = []
        alias_target = None
        if isinstance(member, griffe.Alias):
            export = self.export_location(member)
            if export:
                locations.append(export)
            try:
                obj = member.final_target
            except (griffe.AliasResolutionError, griffe.CyclicAliasError, RecursionError):
                self.issue(public_name, "UNRESOLVED_ALIAS", direct=True)
                self.symbols[public_name] = Symbol(
                    public_name,
                    "unknown",
                    visibility,
                    member.target_path,
                    concerns=("UNRESOLVED_ALIAS",),
                    locations=tuple(locations),
                )
                return None
            alias_target = obj.path
        else:
            obj = member
        if obj.path in self.direct_uncertainty or public_name in self.direct_uncertainty:
            self.issue(public_name, "UNRESOLVED_DEFINITION", direct=True)
            self.symbols[public_name] = Symbol(
                public_name,
                "unknown",
                visibility,
                alias_target,
                concerns=("UNRESOLVED_DEFINITION",),
                locations=tuple(locations),
            )
            return None

        definition = self.location(obj, "definition")
        if definition:
            locations.append(definition)
        deprecated = self.deprecation(obj)
        if deprecated:
            locations.append(deprecated)
        kind = obj.kind.value
        params = None
        calling = None
        returns = None
        annotation = None
        value = None
        concerns: tuple[str, ...] = ()
        if isinstance(obj, griffe.Function):
            if obj.parent is not None and obj.parent.is_class:
                kind = "constructor" if obj.name in {"__init__", "__new__"} else "method"
            params, calling, concerns = self.signature(obj)
            returns = str(obj.returns) if obj.returns is not None else None
        elif isinstance(obj, griffe.Class):
            init = obj.members.get("__init__")
            decl = self.declarations.get(obj.path)
            custom_constructor = "__new__" in obj.members or bool(
                decl and isinstance(decl[1], ast.ClassDef) and decl[1].keywords
            )
            if obj.decorators or custom_constructor:
                concerns = ("DYNAMIC_CONSTRUCTOR",)
            elif isinstance(init, griffe.Function):
                params, calling, concerns = self.signature(init)
                if (signature := self.location(init, "signature")) is not None:
                    locations.append(signature)
                else:
                    params, concerns = None, ("MISSING_SIGNATURE_SOURCE",)
            elif not obj.bases:
                params = ()
            else:
                concerns = ("INHERITED_CONSTRUCTOR",)
            if obj.bases:
                self.issue(public_name, "INHERITED_MEMBERS_UNRESOLVED")
        elif isinstance(obj, griffe.Attribute):
            kind = "property" if "property" in obj.labels else "attribute"
            annotation = str(obj.annotation) if obj.annotation is not None else None
            value = str(obj.value) if obj.value is not None else None
        elif not isinstance(obj, griffe.Module):
            concerns = ("UNSUPPORTED_SYMBOL_KIND",)
        if concerns:
            for concern in concerns:
                self.issue(public_name, concern)
        if kind != "module" and definition is None:
            concerns = (*concerns, "MISSING_DEFINITION_SOURCE")
            self.issue(public_name, "MISSING_DEFINITION_SOURCE", direct=True)
            kind = "unknown"
        if len(returns or "") + len(annotation or "") + len(value or "") > 16_384:
            returns = annotation = value = None
            concerns = (*concerns, "EXPRESSION_LIMIT")
            self.issue(public_name, "EXPRESSION_LIMIT")
        self.symbols[public_name] = Symbol(
            public_name,
            kind,
            visibility,
            alias_target,
            params,
            returns,
            annotation,
            value,
            calling,
            concerns,
            tuple(locations),
        )
        return obj

    def walk(
        self,
        member: griffe.Object | griffe.Alias,
        public_name: str,
        visibility: str,
        depth: int = 0,
        ancestors: frozenset[str] = frozenset(),
    ) -> None:
        if len(self.symbols) >= _MAX_SYMBOLS or len(self.issues) >= 4096 or depth > 16:
            raise ValueError("static API inventory exceeds symbol, diagnostic or recursion bounds")
        obj = self.symbol(member, public_name, visibility)
        if obj is None:
            return
        # Transfer completeness constraints from the definition namespace to its public alias.
        if public_name != obj.path:
            for issue in tuple(self.issues):
                if issue.scope == obj.path or issue.scope.startswith(obj.path + "."):
                    self.issue(public_name + issue.scope[len(obj.path) :], issue.code)
        if obj.path in ancestors:
            self.issue(public_name, "REEXPORT_RECURSION")
            return
        if not isinstance(obj, griffe.Module | griffe.Class):
            return
        explicit = self.exports.get(obj.path)
        children = obj.members
        for name, item in sorted(children.items()):
            if not item.runtime:
                continue
            if isinstance(item, griffe.Alias) and item.wildcard:
                if explicit is None:
                    self.issue(public_name, "UNRESOLVED_WILDCARD")
                continue
            callable_protocol = obj.is_class and name in {"__init__", "__new__", "__call__"}
            if not callable_protocol and (
                (
                    explicit is not None
                    and name not in explicit
                    and not isinstance(item, griffe.Module)
                )
                or (explicit is None and name.startswith("_"))
            ):
                continue
            if explicit is None and isinstance(item, griffe.Alias):
                local = item.target_path.split(".", 1)[0] == obj.path.split(".", 1)[0]
                declaration = self.declarations.get(item.path)
                explicit_alias = (
                    declaration
                    and isinstance(declaration[1], ast.Import | ast.ImportFrom)
                    and any(alias.asname == name for alias in declaration[1].names)
                )
                if not (local or explicit_alias):
                    continue
            try:
                import_name(name)
            except InputError:
                continue
            self.walk(
                item,
                f"{public_name}.{name}",
                "explicit" if explicit is not None and name in explicit else "conventional",
                depth + 1,
                ancestors | {obj.path},
            )
        if explicit is not None:
            for name in explicit - children.keys():
                try:
                    import_name(name)
                except InputError:
                    self.issue(public_name, "INVALID_EXPORT_NAME")
                else:
                    self.issue(f"{public_name}.{name}", "EXPORT_TARGET_MISSING", direct=True)


def extract(root: Path, package: str) -> Analysis:
    if version("griffe") != GRIFFE_VERSION:
        raise ValueError("static API analysis requires the locked Griffe distribution")
    root = root.resolve()
    inventory = Inventory(root)
    inventory.parse()
    loader = griffe.GriffeLoader(
        extensions=griffe.Extensions(),
        search_paths=[root],
        allow_inspection=False,
        force_inspection=False,
        store_source=False,
    )
    try:
        module = loader.load(package, try_relative_path=False, find_stubs_package=False)
    except (KeyError, griffe.LoadingError, ModuleNotFoundError):
        inventory.issue(package, "MODULE_LOAD_INCOMPLETE", direct=True)
    else:
        loader.resolve_aliases(implicit=False, external=False, max_iterations=12)
        for name in sorted(inventory.file_modules):
            try:
                loader.modules_collection.get_member(name)
            except (KeyError, griffe.AliasResolutionError, griffe.CyclicAliasError):
                inventory.issue(name, "MODULE_LOAD_INCOMPLETE", direct=True)
        if isinstance(module, griffe.Module) and isinstance(module.filepath, list):
            inventory.issue(package, "NAMESPACE_LOCAL_PORTION")
        inventory.walk(module, package, "selected")
    return Analysis(
        tuple(sorted(inventory.issues)),
        tuple(inventory.symbols[name] for name in sorted(inventory.symbols)),
    )


def main() -> None:
    root, package, seconds = sys.argv[1:]
    resource.setrlimit(resource.RLIMIT_CPU, (int(seconds), int(seconds) + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (12 * 1024 * 1024, 12 * 1024 * 1024))
    # macOS does not reliably enforce an address-space ceiling. The parent bounds
    # input, output and wall time on both hosts, and Linux has an additional RSS guard.
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    result = extract(Path(root), package)
    sys.stdout.write(stable_json(asdict(result)))


if __name__ == "__main__":
    main()
