"""Read a fixed operator directory without walking links or exposing manifest contents."""

import os
import sqlite3
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any

from packaging.specifiers import SpecifierSet

from refbound.database import connection
from refbound.inputs import InputError, RefboundError, exact_version
from refbound.registry import CATALOGUE
from refbound.repository import _read_at, declared_dependencies
from refbound.store import lookup_version

_SUPPORTED = {lib.package: lib for lib in CATALOGUE}


def _metadata(root: Path) -> tuple[bytes, bytes | None]:
    root = root.absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in root.parts[1:]:
            if part == "..":
                raise InputError("choose a direct project path")
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child

        def read(name: str, limit: int) -> bytes | None:
            try:
                return _read_at(fd, name, limit)
            except FileNotFoundError:
                return None

        return read("pyproject.toml", 262144) or b"", read("uv.lock", 4194304)
    finally:
        os.close(fd)


def project_pins(root: Path) -> dict[str, Any]:
    """Return only curated names and public pins. Ambiguous metadata fails closed."""
    try:
        manifest, lock = _metadata(root)
        declared = declared_dependencies(manifest)
        if declared["diagnostics"]:
            raise InputError("incomplete declarations")
        rows = declared["declarations"]
        pins: dict[str, set[str]] = defaultdict(set)
        uncertain = set()
        constraints: dict[str, list[SpecifierSet]] = defaultdict(list)
        for row in rows:
            key = row["package"]
            if key not in _SUPPORTED:
                continue
            if row["marker"] or row["direct_reference"] or row["origin"] != "pyproject.toml:main":
                uncertain.add(key)
            spec = SpecifierSet(row["specifier"])
            constraints[key].append(spec)
            pins[key].update(s.version for s in spec if s.operator == "==" and "*" not in s.version)
        if lock is not None:
            doc = tomllib.loads(lock.decode())
            packages = doc.get("package")
            if (
                type(doc.get("version")) is not int
                or doc.get("version") != 1
                or not isinstance(packages, list)
                or len(packages) > 4096
            ):
                raise InputError("unsupported lock")
            for item in packages:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    raise InputError("invalid lock entry")
                key = exact_version(item["name"], "0").package
                if key not in _SUPPORTED:
                    continue
                if not isinstance(item.get("version"), str) or not isinstance(
                    item.get("source"), dict
                ):
                    raise InputError("missing locked version")
                if (
                    item.get("resolution-markers")
                    or item.get("marker")
                    or item["source"] != {"registry": "https://pypi.org/simple"}
                ):
                    uncertain.add(key)
                pins[key].add(item["version"])
        result: dict[str, Any] = {}
        for key, values in sorted(pins.items()):
            versions = {exact_version(key, v).version_key: v for v in sorted(values)}
            if len(versions) > 1:
                result[key] = {"status": "PIN_CONFLICT"}
            elif key in uncertain:
                result[key] = {"status": "PIN_CONDITIONAL"}
            elif not versions:
                result[key] = {"status": "PIN_MISSING"}
            else:
                k, v = next(iter(versions.items()))
                lib = _SUPPORTED[key]
                rel = next(
                    (r for r in lib.releases if exact_version(key, r.version).version_key == k),
                    None,
                )
                if not all(s.contains(v, prereleases=True) for s in constraints[key]):
                    result[key] = {"status": "PIN_CONFLICT"}
                elif rel is None:
                    result[key] = {"status": "VERSION_UNAVAILABLE"}
                else:
                    result[key] = {
                        "status": "PINNED",
                        "version": rel.version,
                        "commit": rel.commit,
                        "repository": lib.repository,
                    }
        return {"status": "OK", "dependencies": result}
    except (OSError, ValueError, TypeError, RecursionError, RefboundError):
        return {"status": "INVALID_PROJECT_METADATA", "dependencies": {}}


def resolve_project_pin(root: Path, package: str, database: Path) -> dict[str, str]:
    key = exact_version(package, "0").package
    doc = project_pins(root)
    if doc["status"] != "OK":
        return {"status": doc["status"]}
    pin: dict[str, str] = doc["dependencies"].get(key, {"status": "PIN_MISSING"})
    if pin["status"] != "PINNED":
        return pin
    try:
        with connection(database, vectors=False) as db:
            b = lookup_version(db, key, pin["version"])
            if (
                b
                and b.version == pin["version"]
                and b.commit == pin["commit"]
                and b.repository == pin["repository"]
            ):
                return pin
    except (OSError, sqlite3.Error, RefboundError):
        return {"status": "INDEX_UNAVAILABLE"}
    return {"status": "VERSION_UNAVAILABLE"}
