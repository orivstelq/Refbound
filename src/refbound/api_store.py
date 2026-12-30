"""Publish verified Python API inventories and reconstruct their original source evidence."""

import json
import re
import sqlite3
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from refbound.api_types import (
    ANALYZER,
    Analysis,
    Issue,
    Location,
    Symbol,
    decode_symbol,
    import_name,
    stable_json,
)
from refbound.database import SCHEMA_VERSION, connection, migrate, schema_version, transaction
from refbound.git_source import GitBlob, git_object_digest, read_snapshot, safe_source_path
from refbound.inputs import InputError, Limits, RefboundError, exact_version, repository_key
from refbound.markdown import line_offsets
from refbound.store import Binding, lookup_version

_RESULT_BYTES = 12 * 1024 * 1024
_MAX_QUOTE_BYTES = 64 * 1024


@dataclass(frozen=True)
class ApiLimits:
    analysis_seconds: int = 20

    def __post_init__(self) -> None:
        if type(self.analysis_seconds) is not int or not 1 <= self.analysis_seconds <= 60:
            raise InputError("api.analysis_seconds must be an integer from 1 to 60")


@dataclass(frozen=True)
class ApiScope:
    package: str
    version: str
    repository: str
    commit: str


def logical_scope(binding: Binding) -> ApiScope:
    return ApiScope(binding.package, binding.version, binding.repository, binding.commit)


@dataclass(frozen=True)
class ApiInventory:
    import_package: str
    source_root: str
    mapping_basis: str
    analyzer: str
    issues: tuple[Issue, ...]
    files: int
    symbols: int

    @property
    def completeness(self) -> str:
        return "partial" if self.issues else "complete"


@dataclass(frozen=True)
class Prepared:
    metadata: ApiInventory
    blobs: tuple[GitBlob, ...]
    symbols: tuple[Symbol, ...]


@dataclass(frozen=True)
class BuildResult:
    scope: ApiScope
    schema_version: int
    inventory: ApiInventory
    completeness: str
    reused: bool


def _regular_sources(
    paths: tuple[str, ...], package: str, requested_root: str | None
) -> tuple[str, set[str], tuple[Issue, ...]]:
    if (
        requested_root is not None
        and requested_root != "."
        and not safe_source_path(requested_root)
    ):
        raise InputError("source root must be a safe repository-relative directory")
    roots = (".", "src") if requested_root is None else (requested_root,)
    choices = []
    for root in roots:
        prefix = ("" if root == "." else root + "/") + package.replace(".", "/")
        module = {path for path in paths if path in {prefix + ".py", prefix + ".pyi"}}
        subtree = {
            path
            for path in paths
            if path.startswith(prefix + "/") and path.endswith((".py", ".pyi"))
        }
        if module and subtree:
            raise RefboundError("ambiguous module and package directory for the selected import")
        if module or subtree:
            extensions = tuple(
                Issue(_compiled_name(path, root), "COMPILED_MODULE_UNRESOLVED")
                for path in paths
                if path.startswith(prefix + "/") and path.endswith((".so", ".pyd"))
            )
            choices.append((root, module or subtree, extensions))
    if len(choices) != 1:
        raise RefboundError(
            "no unique committed Python source root; select --source-root explicitly"
        )
    return choices[0]


def _compiled_name(path: str, root: str) -> str:
    parts = Path(path).relative_to(root).parts
    return ".".join((*parts[:-1], parts[-1].split(".", 1)[0]))


def _mapping(metadata: bytes | None, package: str, module: str) -> str:
    names = []
    if metadata is not None:
        if len(metadata) > 65536:
            raise RefboundError("committed pyproject.toml exceeds the API metadata limit")
        try:
            data = tomllib.loads(metadata.decode("utf-8"))
            project_names = (
                data.get("project", {}).get("name"),
                data.get("tool", {}).get("poetry", {}).get("name"),
            )
            configured = data.get("tool", {}).get("flit", {}).get("module", {}).get("name")
            if configured is not None and configured != module:
                raise RefboundError("selected import disagrees with committed Flit module metadata")
            names = [
                exact_version(value, "0").package for value in project_names if value is not None
            ]
        except (ValueError, AttributeError, TypeError, InputError) as error:
            raise RefboundError("cannot validate the committed distribution metadata") from error
    if names:
        if set(names) != {package}:
            raise RefboundError(
                "committed distribution name disagrees with the exact version binding"
            )
        return "project_metadata_and_explicit_import"
    normalized = exact_version(module, "0").package if not module.startswith("_") else ""
    if normalized != package:
        raise RefboundError(
            "differently named imports require a matching distribution name in "
            "committed pyproject.toml"
        )
    return "matching_import_name_and_operator_binding"


def _worker(root: Path, module: str, settings: ApiLimits) -> Analysis:
    with (root / "result.json").open("w+b") as output, (root / "stderr").open("w+b") as errors:
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-m",
                    "refbound.api_extract",
                    str(root / "source"),
                    module,
                    str(settings.analysis_seconds),
                ],
                cwd=root,
                env={"LC_ALL": "C", "PATH": "", "HOME": str(root)},
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                timeout=settings.analysis_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise RefboundError("static API analysis exceeded its wall-time limit") from error
        if result.returncode != 0:
            size = errors.seek(0, 2)
            errors.seek(max(0, size - 900))
            detail = errors.read(900).decode("utf-8", "replace").strip()
            raise RefboundError(f"static API worker failed (exit {result.returncode}): {detail!r}")
        output.seek(0)
        raw = output.read(_RESULT_BYTES + 1)
        if len(raw) > _RESULT_BYTES:
            raise RefboundError("static API worker exceeded its output limit")
    try:
        data = json.loads(raw)
        return Analysis(
            tuple(Issue(**item) for item in data["issues"]),
            tuple(decode_symbol(item) for item in data["symbols"]),
        )
    except (ValueError, TypeError, KeyError, RecursionError) as error:
        raise RefboundError("static API worker returned an invalid inventory") from error


def _prepare(
    repo: Path,
    binding: Binding,
    module: str,
    requested_root: str | None,
    limits: Limits,
    settings: ApiLimits,
) -> Prepared:
    selected_root: str | None = None
    extra: tuple[Issue, ...] = ()

    def select(paths: tuple[str, ...]) -> set[str]:
        nonlocal selected_root, extra
        selected_root, files, extra = _regular_sources(paths, module, requested_root)
        if "pyproject.toml" in paths:
            files.add("pyproject.toml")
        return files

    snapshot = read_snapshot(repo, binding.commit, limits, select)
    if snapshot.commit != binding.commit or selected_root is None:
        raise RefboundError("Git snapshot differs from the immutable package binding")
    metadata = next((blob.raw for blob in snapshot.blobs if blob.path == "pyproject.toml"), None)
    basis = _mapping(metadata, binding.package, module)
    blobs = tuple(blob for blob in snapshot.blobs if blob.path != "pyproject.toml")
    paths = {blob.path for blob in blobs}

    with TemporaryDirectory(prefix="refbound-static-") as directory:
        root = Path(directory)
        stage = root / "source"
        stage.mkdir()
        prefix_names: dict[str, str] = {}
        for blob in blobs:
            # Runtime source is the attribution basis when a neighboring stub exists.
            if blob.path.endswith(".pyi") and blob.path[:-1] in paths:
                continue
            relative = Path(blob.path).relative_to(selected_root)
            for part in (*relative.parents, relative):
                original = part.as_posix()
                if prefix_names.setdefault(original.casefold(), original) != original:
                    raise RefboundError(
                        "Python source paths collide on a case-insensitive filesystem"
                    )
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(blob.raw)
        analysis = _worker(root, module, settings)

    prefix = "" if selected_root == "." else selected_root + "/"
    symbols = tuple(
        replace(
            symbol,
            locations=tuple(
                replace(location, path=prefix + location.path) for location in symbol.locations
            ),
        )
        for symbol in analysis.symbols
    )
    issues = tuple(sorted(set((*analysis.issues, *extra))))
    if len(issues) > 4096:
        raise RefboundError("static API diagnostics exceed their inventory limit")
    return Prepared(
        ApiInventory(module, selected_root, basis, ANALYZER, issues, len(blobs), len(symbols)),
        blobs,
        symbols,
    )


def get_inventory(db: sqlite3.Connection, binding: Binding) -> ApiInventory | None:
    if schema_version(db) < SCHEMA_VERSION:
        return None
    row = db.execute(
        """
        SELECT import_package,source_root,mapping_basis,analyzer,issues,files,symbols
        FROM api_snapshots WHERE snapshot_id = ? AND package = ?
        """,
        (binding.snapshot_id, binding.package),
    ).fetchone()
    if row is None:
        return None
    module, root, mapping, fingerprint, issues, files, symbols = row
    return ApiInventory(
        module,
        root,
        mapping,
        fingerprint,
        tuple(Issue(**item) for item in json.loads(issues)),
        files,
        symbols,
    )


def _publish(db: sqlite3.Connection, binding: Binding, prepared: Prepared) -> None:
    info = prepared.metadata
    key = (binding.snapshot_id, binding.package)
    db.execute(
        "INSERT INTO api_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            *key,
            info.import_package,
            info.source_root,
            info.mapping_basis,
            info.analyzer,
            stable_json([asdict(issue) for issue in info.issues]),
            info.files,
            info.symbols,
        ),
    )
    db.executemany(
        "INSERT INTO api_files VALUES (?, ?, ?, ?, ?, ?)",
        (
            (*key, blob.path, blob.oid, sha256(blob.raw).hexdigest(), blob.raw)
            for blob in prepared.blobs
        ),
    )
    _insert_symbols(db, binding, prepared.metadata.import_package, prepared.blobs, prepared.symbols)


def _insert_symbols(
    db: sqlite3.Connection,
    binding: Binding,
    import_package: str,
    blobs: tuple[GitBlob, ...],
    symbols: tuple[Symbol, ...],
) -> None:
    key = (binding.snapshot_id, binding.package)
    files = {blob.path: line_offsets(blob.raw) for blob in blobs}
    for symbol in symbols:
        if symbol.name != import_package and not symbol.name.startswith(import_package + "."):
            raise RefboundError("static symbol is outside the selected import surface")
        db.execute(
            "INSERT INTO api_symbols VALUES (?, ?, ?, ?)",
            (*key, symbol.name, stable_json(asdict(symbol))),
        )
        for location in symbol.locations:
            offsets = files.get(location.path, [])
            first, last = location.start_line, location.end_line
            if not 1 <= first <= last < len(offsets):
                raise RefboundError("static API location is outside its verified source file")
            start, end = offsets[first - 1], offsets[last]
            if end - start > _MAX_QUOTE_BYTES:
                raise RefboundError("static API evidence exceeds its quote size limit")
            db.execute(
                "INSERT INTO api_locations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*key, symbol.name, location.role, location.path, start, end, first, last),
            )


def _add_call_protocol(
    db: sqlite3.Connection, binding: Binding, existing: ApiInventory, prepared: Prepared
) -> None:
    """Extend a legacy inventory without invalidating its earlier citation references."""
    info = prepared.metadata
    key = (binding.snapshot_id, binding.package)
    old = dict(
        db.execute("SELECT name, shape FROM api_symbols WHERE snapshot_id = ? AND package = ?", key)
    )
    new = {symbol.name: symbol for symbol in prepared.symbols}
    added = new.keys() - old.keys()
    if (
        (
            existing.import_package,
            existing.source_root,
            existing.mapping_basis,
            existing.analyzer,
            existing.files,
        )
        != (info.import_package, info.source_root, info.mapping_basis, info.analyzer, info.files)
        or not added
        or any(not name.endswith(".__call__") for name in added)
        or any(
            name not in new or data != stable_json(asdict(new[name])) for name, data in old.items()
        )
        or tuple(issue for issue in info.issues if issue.scope not in added) != existing.issues
    ):
        raise RefboundError("a different static analysis is already published for this snapshot")
    _insert_symbols(
        db, binding, info.import_package, prepared.blobs, tuple(new[name] for name in sorted(added))
    )
    db.execute(
        "UPDATE api_snapshots SET issues = ?, symbols = ? WHERE snapshot_id = ? AND package = ?",
        (stable_json([asdict(issue) for issue in info.issues]), info.symbols, *key),
    )


def build_api(
    database: Path,
    package: str,
    version: str,
    repo: Path,
    module: str,
    *,
    source_root: str | None = None,
    repository: str | None = None,
    limits: Limits = Limits(),
    settings: ApiLimits = ApiLimits(),
) -> BuildResult:
    module = import_name(module)
    with connection(database) as db:
        binding = lookup_version(db, package, version)
    if binding is None:
        raise RefboundError("build-api requires an already indexed exact package version")
    if repository is not None and repository_key(repository) != binding.repository:
        raise RefboundError("requested repository disagrees with the indexed package binding")

    prepared = _prepare(repo, binding, module, source_root, limits, settings)
    with connection(database, "rw") as db, transaction(db, write=True):
        if lookup_version(db, binding.package, binding.version) != binding:
            raise RefboundError("indexed binding changed before API publication")
        migrate(db, SCHEMA_VERSION)
        existing = get_inventory(db, binding)
        if existing is not None:
            check_inventory(db, binding, existing)
            if existing != prepared.metadata:
                _add_call_protocol(db, binding, existing, prepared)
        else:
            _publish(db, binding, prepared)
        return BuildResult(
            logical_scope(binding),
            schema_version(db),
            prepared.metadata,
            prepared.metadata.completeness,
            existing == prepared.metadata,
        )


def check_inventory(db: sqlite3.Connection, binding: Binding, info: ApiInventory) -> None:
    key = (binding.snapshot_id, binding.package)
    expected = (info.files, info.symbols)
    actual = db.execute(
        """SELECT (SELECT count(*) FROM api_files WHERE snapshot_id = ? AND package = ?),
                  (SELECT count(*) FROM api_symbols WHERE snapshot_id = ? AND package = ?)""",
        (*key, *key),
    ).fetchone()
    if actual != expected:
        raise RefboundError("static inventory counts disagree with stored sources or symbols")
    for blob, digest, raw in db.execute(
        "SELECT blob_oid, sha256, original FROM api_files WHERE snapshot_id = ? AND package = ?",
        key,
    ):
        _verify_blob(binding.commit, blob, digest, raw)


def api_inventory(db: sqlite3.Connection) -> tuple[BuildResult, ...]:
    if schema_version(db) < SCHEMA_VERSION:
        return ()
    from refbound.store import list_versions

    result = []
    checked: set[tuple[int, str]] = set()
    for binding in list_versions(db):
        info = get_inventory(db, binding)
        if info is not None:
            key = (binding.snapshot_id, binding.package)
            if key not in checked:
                check_inventory(db, binding, info)
                checked.add(key)
            result.append(
                BuildResult(
                    logical_scope(binding),
                    SCHEMA_VERSION,
                    info,
                    info.completeness,
                    True,
                )
            )
    return tuple(result)


@dataclass(frozen=True)
class ApiReference:
    package: str
    version: str
    repository: str
    commit: str
    symbol: str
    analyzer: str
    role: str
    source_path: str
    blob_oid: str
    source_sha256: str
    start_byte: int
    end_byte: int
    start_line: int
    end_line: int
    reference_id: str = ""

    def fingerprint(self) -> str:
        fields = asdict(self)
        del fields["reference_id"]
        return "refbound:a1:" + sha256(stable_json(fields).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class ApiCitation:
    reference: ApiReference
    quote: str
    citation_status: str = "verified"


def _verify_blob(commit: str, blob: str, digest: str, raw: bytes) -> None:
    algorithm = "sha256" if len(commit) == 64 else "sha1"
    if (
        not isinstance(raw, bytes)
        or len(raw) > Limits().file_bytes
        or sha256(raw).hexdigest() != digest
        or git_object_digest(algorithm, "blob", raw) != blob
    ):
        raise RefboundError("Python source SHA-256 or Git blob identity does not match")


def citations(
    db: sqlite3.Connection, binding: Binding, info: ApiInventory, symbol: Symbol
) -> tuple[ApiCitation, ...]:
    out = []
    expected = set(symbol.locations)
    for role, path, blob, digest, raw, start, end, first, last in db.execute(
        """
        SELECT l.role,f.path,f.blob_oid,f.sha256,f.original,
               l.start_byte,l.end_byte,l.start_line,l.end_line
        FROM api_locations l JOIN api_files f USING(snapshot_id,package,path)
        WHERE l.snapshot_id = ? AND l.package = ? AND l.name = ?
        ORDER BY l.role
        """,
        (binding.snapshot_id, binding.package, symbol.name),
    ):
        _verify_blob(binding.commit, blob, digest, raw)
        offsets = line_offsets(raw)
        if (
            not safe_source_path(path)
            or not 1 <= first <= last < len(offsets)
            or not 0 <= start < end <= len(raw)
            or end - start > _MAX_QUOTE_BYTES
            or (start, end) != (offsets[first - 1], offsets[last])
            or Location(role, path, first, last) not in expected
        ):
            raise RefboundError("Python API citation span is invalid")
        expected.remove(Location(role, path, first, last))
        quote = raw[start:end].decode("utf-8")
        if symbol.kind in {"function", "method", "class", "constructor"} and role in {
            "definition",
            "signature",
        }:
            name = (
                "__init__"
                if role == "signature"
                else (symbol.alias_target or symbol.name).split(".")[-1]
            )
            if not re.search(rf"(?m)^\s*(?:async\s+)?(?:def|class)\s+{re.escape(name)}\b", quote):
                raise RefboundError(
                    "Python API citation does not contain its attributed definition"
                )
        ref = ApiReference(
            binding.package,
            exact_version(binding.package, binding.version).version_key,
            binding.repository,
            binding.commit,
            symbol.name,
            info.analyzer,
            role,
            path,
            blob,
            digest,
            start,
            end,
            first,
            last,
        )
        out.append(ApiCitation(replace(ref, reference_id=ref.fingerprint()), quote))
    if expected:
        raise RefboundError("static API symbol is missing an attributed source location")
    if symbol.kind not in {"module", "unknown"} and not any(
        item.reference.role == "definition" for item in out
    ):
        raise RefboundError("static API symbol is missing its source definition")
    if (
        symbol.kind == "class"
        and symbol.parameters is not None
        and symbol.calling is not None
        and not any(item.reference.role == "signature" for item in out)
    ):
        raise RefboundError("static API class is missing its constructor citation")
    return tuple(out)


def get_symbol(db: sqlite3.Connection, binding: Binding, name: str) -> Symbol | None:
    row = db.execute(
        "SELECT shape FROM api_symbols WHERE snapshot_id = ? AND package = ? AND name = ?",
        (binding.snapshot_id, binding.package, name),
    ).fetchone()
    if row is None:
        return None
    symbol = decode_symbol(json.loads(row[0]))
    if symbol.name != name:
        raise RefboundError("stored API symbol disagrees with its logical key")
    return symbol


def verify_api_citation(
    database: Path,
    package: str,
    version: str,
    ref: ApiReference,
    quote: str,
) -> ApiCitation:
    target = exact_version(package, version)
    numeric = (ref.start_byte, ref.end_byte, ref.start_line, ref.end_line)
    strings = (
        ref.package,
        ref.version,
        ref.repository,
        ref.commit,
        ref.symbol,
        ref.analyzer,
        ref.role,
        ref.source_path,
        ref.blob_oid,
        ref.source_sha256,
        ref.reference_id,
    )
    if (
        any(not isinstance(value, str) or len(value) > 1024 for value in strings)
        or any(type(value) is not int for value in numeric)
        or (ref.package, ref.version) != (target.package, target.version_key)
        or not safe_source_path(ref.source_path)
        or not 0 <= ref.start_byte < ref.end_byte <= Limits().file_bytes
        or not 1 <= ref.start_line <= ref.end_line <= Limits().file_bytes
        or not isinstance(quote, str)
        or len(quote.encode("utf-8")) > _MAX_QUOTE_BYTES
        or ref.reference_id != ref.fingerprint()
    ):
        raise RefboundError("API reference or requested exact version disagrees")
    name = import_name(ref.symbol)
    with connection(database) as db, transaction(db):
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * 1024 * 1024)
        binding = lookup_version(db, package, version)
        if binding is None or (binding.repository, binding.commit) != (ref.repository, ref.commit):
            raise RefboundError("API citation has no matching exact snapshot")
        info = get_inventory(db, binding)
        if info is None or info.analyzer != ref.analyzer or info.analyzer != ANALYZER:
            raise RefboundError("API citation has no compatible analyzer snapshot")
        symbol = get_symbol(db, binding, name)
        if symbol is not None:
            for citation in citations(db, binding, info, symbol):
                if citation.reference == ref and citation.quote == quote:
                    return citation
    raise RefboundError("API citation reference or verbatim quote differs from verified source")
