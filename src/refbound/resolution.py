"""Conservative resolution of an exact indexed package target."""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from packaging.markers import Marker, default_environment
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import InvalidName, canonicalize_name

from refbound.inputs import InputError, PackageVersion, exact_version

_LOCK_BYTES = 2 * 1024 * 1024
_MAX_NODES = 4096
_MAX_EDGES = 16384
# uv features that do not change package selection can be ignored.
_LOCK_KEYS = {"version", "revision", "requires-python", "resolution-markers", "package", "options"}
_NODE_KEYS = {
    "name",
    "version",
    "source",
    "resolution-markers",
    "dependencies",
    "optional-dependencies",
    "dev-dependencies",
    "metadata",
    "wheels",
    "sdist",
}
_ENVIRONMENT = frozenset(default_environment())


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str


@dataclass(frozen=True)
class Resolution:
    target: PackageVersion | None
    verdict: str
    diagnostic: Diagnostic | None = None


class LockError(ValueError):
    def __init__(self, code: str, message: str, *, ambiguous: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.ambiguous = ambiguous


def _unsupported() -> LockError:
    return LockError(
        "LOCKFILE_UNSUPPORTED", "use a supported single-project uv.lock or an exact pin"
    )


def _ambiguity(code: str, detail: str) -> LockError:
    return LockError(code, detail, ambiguous=True)


def _name(value: object) -> str:
    if not isinstance(value, str) or len(value) > 200:
        raise InvalidName("invalid package name")
    return canonicalize_name(value, validate=True)


def _marker(expression: object, environment: Mapping[str, str]) -> bool:
    try:
        if not isinstance(expression, str) or not 1 <= len(expression) <= 512:
            raise ValueError
        mark = Marker(expression)
        # packaging supplies defaults for extras and unknown contexts. uv group/extra
        # selection is not encoded by a PEP 508 host environment alone.
        canonical = re.sub(r'"[^"]*"', '""', str(mark))
        variables = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", canonical)) - {
            "and",
            "or",
            "in",
            "not",
        }
        if not variables <= _ENVIRONMENT or any(not environment.get(key) for key in variables):
            raise ValueError
        return mark.evaluate(environment=environment, context="lock_file")
    except (ValueError, KeyError, RecursionError) as error:
        raise _ambiguity(
            "LOCKFILE_MARKER_UNRESOLVED", "an applicable lock marker cannot be evaluated"
        ) from error


def _active(raw: object, environment: Mapping[str, str]) -> bool:
    if not isinstance(raw, list) or len(raw) > 64:
        raise _unsupported()
    return any([_marker(expression, environment) for expression in raw]) if raw else True


def _source(raw: object) -> tuple[str, str]:
    if not isinstance(raw, dict) or len(raw) != 1:
        raise _unsupported()
    kind, value = next(iter(raw.items()))
    if kind not in {"registry", "editable", "virtual", "directory", "git", "url", "path"} or (
        not isinstance(value, str) or not 1 <= len(value) <= 2048
    ):
        raise _unsupported()
    return kind, value


@dataclass(frozen=True)
class Edge:
    package: str
    version_key: str | None
    source: tuple[str, str] | None
    marker: str | None
    extras: tuple[str, ...]


@dataclass(frozen=True)
class Entry:
    version: PackageVersion
    source: tuple[str, str]
    markers: list[str]
    dependencies: tuple[Edge, ...]
    extras: dict[str, tuple[Edge, ...]]
    groups: dict[str, tuple[Edge, ...]]


def _edges(raw: object) -> tuple[Edge, ...]:
    if not isinstance(raw, list) or len(raw) > _MAX_EDGES:
        raise _unsupported()
    out = []
    for edge in raw:
        if not isinstance(edge, dict) or edge.keys() - {
            "name",
            "version",
            "source",
            "marker",
            "extra",
        }:
            raise _unsupported()
        name = _name(edge.get("name"))
        key = exact_version(name, edge["version"]).version_key if "version" in edge else None
        source = _source(edge["source"]) if "source" in edge else None
        marker = edge.get("marker")
        extras = edge.get("extra", [])
        if (marker is not None and not isinstance(marker, str)) or (
            not isinstance(extras, list) or len(extras) > 32
        ):
            raise _unsupported()
        out.append(Edge(name, key, source, marker, tuple(_name(value) for value in extras)))
    return tuple(out)


def _groups(raw: object) -> dict[str, tuple[Edge, ...]]:
    if not isinstance(raw, dict) or len(raw) > 64:
        raise _unsupported()
    return {_name(name): _edges(edges) for name, edges in raw.items()}


def _entries(data: dict[str, Any], environment: Mapping[str, str]) -> list[Entry]:
    packages = data.get("package", [])
    if data.keys() - _LOCK_KEYS or type(data.get("version")) is not int or data["version"] != 1:
        raise _unsupported()
    revision = data.get("revision", 1)
    requirement = data.get("requires-python")
    if (
        type(revision) is not int
        or not 1 <= revision <= 5
        or (
            not isinstance(packages, list)
            or not 1 <= len(packages) <= _MAX_NODES
            or not isinstance(requirement, str)
            or len(requirement) > 512
        )
    ):
        raise _unsupported()
    if not SpecifierSet(requirement).contains(environment["python_full_version"], prereleases=True):
        raise LockError(
            "LOCKFILE_ENVIRONMENT_MISMATCH", "the local Python is outside the lock range"
        )
    if not _active(data.get("resolution-markers", []), environment):
        raise LockError(
            "LOCKFILE_ENVIRONMENT_MISMATCH", "the local environment is outside the lock"
        )
    entries = []
    edges = 0
    for row in packages:
        if (
            not isinstance(row, dict)
            or row.keys() - _NODE_KEYS
            or (not isinstance(row.get("name"), str) or not isinstance(row.get("version"), str))
        ):
            raise _unsupported()
        markers = row.get("resolution-markers", [])
        if not isinstance(markers, list) or len(markers) > 64:
            raise _unsupported()
        item = Entry(
            exact_version(row["name"], row["version"]),
            _source(row.get("source")),
            markers,
            _edges(row.get("dependencies", [])),
            _groups(row.get("optional-dependencies", {})),
            _groups(row.get("dev-dependencies", {})),
        )
        edges += (
            len(item.dependencies)
            + sum(map(len, item.extras.values()))
            + sum(map(len, item.groups.values()))
        )
        if edges > _MAX_EDGES:
            raise _unsupported()
        entries.append(item)
    return entries


def _select(entries: list[Entry], package: str, env: Mapping[str, str]) -> PackageVersion:
    roots = [i for i, x in enumerate(entries) if x.source in {("editable", "."), ("virtual", ".")}]
    if len(roots) != 1 or not _active(entries[roots[0]].markers, env):
        raise _unsupported()
    root = entries[roots[0]]
    by_name: dict[str, list[int]] = {}
    reverse: dict[str, set[str]] = {}
    for i, node in enumerate(entries):
        own = node.version.package
        by_name.setdefault(own, []).append(i)
        for edge in (*node.dependencies, *(e for extra in node.extras.values() for e in extra)):
            reverse.setdefault(edge.package, set()).add(own)
    relevant = {package}
    work = [package]
    while work:
        for parent in reverse.get(work.pop(), set()) - relevant:
            relevant.add(parent)
            work.append(parent)

    # Evaluate only graph branches that can reach the requested distribution.
    def visit(start: tuple[Edge, ...]) -> set[int]:
        pending = list(start)
        seen: set[tuple[int, tuple[str, ...]]] = set()
        found: set[int] = set()
        for _ in range(_MAX_EDGES):
            if not pending:
                return found
            edge = pending.pop()
            if edge.package not in relevant or (
                edge.marker is not None and not _marker(edge.marker, env)
            ):
                continue
            matches = [
                i
                for i in by_name.get(edge.package, ())
                if (edge.version_key is None or entries[i].version.version_key == edge.version_key)
                and (edge.source is None or entries[i].source == edge.source)
                and _active(entries[i].markers, env)
            ]
            if len(matches) != 1:
                raise _ambiguity(
                    "LOCKFILE_CONFLICT", "an applicable dependency lacks a unique locked entry"
                )
            i = matches[0]
            if (i, edge.extras) in seen:
                continue
            seen.add((i, edge.extras))
            node = entries[i]
            if node.version.package == package:
                found.add(i)
            pending.extend(node.dependencies)
            for extra in edge.extras:
                if extra not in node.extras:
                    raise _unsupported()
                pending.extend(node.extras[extra])
        raise _unsupported()

    base = {roots[0]} if root.version.package == package else visit(root.dependencies)
    optional = visit(
        tuple(edge for group in (*root.groups.values(), *root.extras.values()) for edge in group)
    )
    if len(base | optional) > 1 or (not base and optional):
        raise _ambiguity(
            "LOCKFILE_GROUP_CONFLICT", "the target depends on source or group selection"
        )
    if not base:
        raise LockError(
            "LOCKFILE_TARGET_MISSING", "the target is absent from the applicable locked graph"
        )
    chosen = entries[next(iter(base))]
    kind, source = chosen.source
    if kind != "registry" or urlsplit(source).scheme not in {"https", "http"}:
        raise LockError(
            "LOCKFILE_SOURCE_UNSUPPORTED", "use an exact pin for this non-registry source"
        )
    return chosen.version


def resolve_version(
    package: str,
    pin: str | None,
    lockfile: Path | None,
    environment: Mapping[str, str] | None = None,
) -> Resolution:
    try:
        name = _name(package)
    except InvalidName:
        return Resolution(
            None, "VERSION_UNAVAILABLE", Diagnostic("INVALID_PACKAGE", "invalid package name")
        )
    if pin is not None:
        try:
            # A single PEP 440 equality pin is just as exact as a bare version.
            value = pin[2:] if pin.startswith("==") and not pin.startswith("===") else pin
            return Resolution(exact_version(name, value), "RESOLVED")
        except InputError:
            try:
                specifier = SpecifierSet(pin) if len(pin) <= 128 else SpecifierSet()
            except InvalidSpecifier:
                specifier = SpecifierSet()
            if str(specifier):
                return Resolution(
                    None,
                    "VERSION_AMBIGUOUS",
                    Diagnostic("VERSION_RANGE", "supply an exact version"),
                )
            return Resolution(
                None,
                "VERSION_UNAVAILABLE",
                Diagnostic("INVALID_VERSION", "invalid exact PEP 440 version"),
            )
    if lockfile is None:
        return Resolution(
            None,
            "VERSION_UNAVAILABLE",
            Diagnostic("VERSION_REQUIRED", "supply --version or --lockfile"),
        )
    try:
        if not lockfile.is_file():
            return Resolution(
                None,
                "VERSION_UNAVAILABLE",
                Diagnostic("LOCKFILE_UNREADABLE", "select a readable regular uv.lock file"),
            )
        with lockfile.open("rb") as file:
            raw = file.read(_LOCK_BYTES + 1)
    except OSError:
        return Resolution(
            None,
            "VERSION_UNAVAILABLE",
            Diagnostic("LOCKFILE_UNREADABLE", "select a readable regular uv.lock file"),
        )
    return resolve_lock(name, raw, environment)


def resolve_lock(name: str, raw: bytes, environment: Mapping[str, str] | None = None) -> Resolution:
    """Resolve an exact entry from already bounded, operator-selected uv lock bytes."""
    try:
        if len(raw) > _LOCK_BYTES:
            raise _unsupported()
        env: Mapping[str, str] = (
            {key: str(value) for key, value in default_environment().items()}
            if environment is None
            else environment
        )
        data = tomllib.loads(raw.decode("utf-8"))
        return Resolution(_select(_entries(data, env), name, env), "RESOLVED")
    except LockError as error:
        return Resolution(
            None,
            "VERSION_AMBIGUOUS" if error.ambiguous else "VERSION_UNAVAILABLE",
            Diagnostic(error.code, str(error)),
        )
    except (OSError, ValueError, TypeError, KeyError, RecursionError, InputError):
        return Resolution(
            None,
            "VERSION_UNAVAILABLE",
            Diagnostic("LOCKFILE_UNSUPPORTED", "the lock could not be parsed or is unsupported"),
        )
