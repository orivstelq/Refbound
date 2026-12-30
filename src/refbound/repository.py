"""Bounded, static repository dependency and upgrade reports."""

import os
import stat
import tomllib
from dataclasses import asdict
from email.parser import BytesHeaderParser
from hashlib import sha256
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement

from refbound.api_compare import structural_changes
from refbound.call_gate import check_call_sites
from refbound.caller import MAX_CALLER_BYTES, CallSite, scan_source
from refbound.inputs import InputError, RefboundError, exact_version
from refbound.resolution import resolve_lock

_METADATA_BYTES = 2 * 1024 * 1024
_MAX_ENTRIES = 20_000
_MAX_PYTHON_FILES = 512
_MAX_PYTHON_BYTES = 8 * 1024 * 1024
_MAX_CALLS = 2048
_MAX_IMPORTS = 2048
_SKIP = {"build", "dist", "venv", "__pycache__", "node_modules"}


def _read_at(directory: int, name: str, limit: int) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise InputError("expected a regular non-symlink file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise InputError(f"input exceeds the {limit}-byte limit")
    return data


def _requirements(raw: bytes, name: str) -> tuple[list[tuple[str, str]], list[str]]:
    warnings: list[str] = []
    text = raw.decode("utf-8")
    rows: list[tuple[str, str]] = []
    if name != "pyproject.toml":
        for line in text.splitlines():
            line = line.split(" #", 1)[0].strip()
            if line and not line.startswith("#"):
                rows.append((name, line))
        return rows, warnings
    data = tomllib.loads(text)
    project = data.get("project", {})
    if not isinstance(project, dict):
        raise InputError("invalid [project] table")
    if "dependencies" in project.get("dynamic", []):
        warnings.append("dynamic-project-dependencies")
    tables = (
        ("optional", project.get("optional-dependencies", {})),
        ("group", data.get("dependency-groups", {})),
    )
    groups = [("main", project.get("dependencies", []))]
    for category, table in tables:
        if not isinstance(table, dict):
            raise InputError("invalid dependency group table")
        groups.extend((f"{category}:{key}", value) for key, value in table.items())
    for group, values in groups:
        if not isinstance(values, list):
            raise InputError("invalid dependency list")
        for value in values:
            if group.startswith("group:") and isinstance(value, dict) and "include-group" in value:
                # All groups are reported as declared; inclusion is not resolved.
                warnings.append("dependency-group-inclusion-not-expanded")
            elif isinstance(value, str):
                rows.append((f"{name}:{group}", value))
            else:
                raise InputError("invalid dependency entry")
    return rows, warnings


def declared_dependencies(
    raw: bytes, name: str = "pyproject.toml", package: str | None = None
) -> dict[str, Any]:
    canonical = exact_version(package, "0").package if package is not None else None
    try:
        rows, notes = _requirements(raw, name)
    except (ValueError, TypeError, RecursionError) as error:
        raise InputError("invalid dependency metadata") from error
    if len(rows) > 4096:
        raise InputError("dependency metadata exceeds the 4096-entry limit")
    declared: list[dict[str, Any]] = []
    unsupported = 0
    for where, line in rows:
        try:
            if len(line) > 4096:
                raise InvalidRequirement("requirement exceeds length limit")
            req = Requirement(line)
            key = exact_version(req.name, "0").package
        except (InvalidRequirement, InputError, RecursionError):
            unsupported += 1
            continue
        if canonical is None or canonical == key:
            declared.append(
                {
                    "package": key,
                    "origin": where,
                    "specifier": str(req.specifier),
                    "extras": sorted(req.extras),
                    "marker": str(req.marker or ""),
                    "direct_reference": req.url is not None,
                }
            )
    diagnostics: list[dict[str, Any]] = [
        {"path": name, "reason": note} for note in sorted(set(notes))
    ]
    if unsupported:
        diagnostics.append(
            {"path": name, "reason": "unsupported-requirements", "count": unsupported}
        )
    return {"response_schema_version": 1, "declarations": declared, "diagnostics": diagnostics}


def _installed(site: Path, package: str) -> list[str]:
    root = os.open(site, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    versions = set()
    try:
        with os.scandir(root) as entries:
            for count, entry in enumerate(entries, 1):
                if count > _MAX_ENTRIES:
                    raise InputError("installed metadata directory exceeds entry limit")
                if not entry.name.endswith(".dist-info") or not entry.is_dir(follow_symlinks=False):
                    continue
                stem, sep, _ = entry.name.removesuffix(".dist-info").rpartition("-")
                if not sep or stem.lower().replace("_", "-") != package:
                    continue
                fd = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
                try:
                    message = BytesHeaderParser().parsebytes(
                        _read_at(fd, "METADATA", _METADATA_BYTES)
                    )
                    names, pins = message.get_all("Name", []), message.get_all("Version", [])
                    if len(names) != 1 or len(pins) != 1:
                        raise InputError("installed metadata has no unique name and version")
                    pin = exact_version(str(names[0]), str(pins[0]))
                    if pin.package != package:
                        raise InputError(
                            "installed distribution metadata disagrees with its directory"
                        )
                    versions.add(pin.version)
                finally:
                    os.close(fd)
    finally:
        os.close(root)
    return sorted(versions)


def dependencies(
    root: Path, package: str | None = None, site_packages: Path | None = None
) -> dict[str, Any]:
    canonical = exact_version(package, "0").package if package is not None else None
    if site_packages is not None and canonical is None:
        raise InputError("--site-packages needs a selected package")
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    declared: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    locked = None
    lock_state = "not-requested" if canonical is None else "missing"
    try:
        for name in ("pyproject.toml", "requirements.txt", "requirements-dev.txt"):
            try:
                raw = _read_at(directory, name, _METADATA_BYTES)
                parsed = declared_dependencies(raw, name, canonical)
                declared.extend(parsed["declarations"])
                diagnostics.extend(parsed["diagnostics"])
            except FileNotFoundError:
                continue
            except (OSError, ValueError, InputError, TypeError, RecursionError):
                diagnostics.append({"path": name, "reason": "unreadable-unsupported-or-over-limit"})
        if canonical is not None:
            try:
                resolution = resolve_lock(
                    canonical, _read_at(directory, "uv.lock", _METADATA_BYTES)
                )
                lock_state = resolution.verdict
                if resolution.target is not None:
                    locked = resolution.target.version
                if resolution.diagnostic:
                    diagnostics.append({"path": "uv.lock", **asdict(resolution.diagnostic)})
            except FileNotFoundError:
                pass
            except (OSError, InputError):
                lock_state = "unreadable-unsupported-or-over-limit"
    finally:
        os.close(directory)
    installed = None
    if site_packages is not None and canonical is not None:
        installed = _installed(site_packages, canonical)
    return {
        "response_schema_version": 1,
        "package": canonical,
        "declarations": declared,
        "uv_lock": {"status": lock_state, "version": locked},
        "installed_versions": installed,
        "diagnostics": diagnostics,
    }


def audit_repository(
    database: Path,
    root: Path,
    package: str,
    new: str,
    import_package: str,
    *,
    old: str | None = None,
    site_packages: Path | None = None,
) -> dict[str, Any]:
    metadata = dependencies(root, package, site_packages)
    observed = (
        [*metadata["installed_versions"]] if metadata["installed_versions"] is not None else []
    )
    if locked := metadata["uv_lock"]["version"]:
        observed.append(locked)
    observed_keys = {exact_version(package, version).version_key for version in observed}
    if old is None:
        if len(observed_keys) != 1:
            raise InputError("cannot select one verified baseline; supply --from-version")
        old = observed[0]
    baseline = exact_version(package, old)
    conflict = bool(observed_keys - {baseline.version_key})
    if root.is_symlink():
        raise InputError("select a non-symlink repository root")
    calls: list[CallSite] = []
    locations: list[str] = []
    imports: list[dict[str, Any]] = []
    skipped = []
    files = size = entries = 0
    digest = sha256()

    def traversal_error(error: OSError) -> None:
        raise RefboundError("could not traverse the repository safely") from error

    for path, directories, names, fd in os.fwalk(
        root, onerror=traversal_error, follow_symlinks=False
    ):
        entries += len(directories) + len(names)
        if entries > _MAX_ENTRIES:
            raise InputError(
                "repository exceeds the traversal limit; audit a smaller source directory"
            )
        directories[:] = sorted(
            name for name in directories if not name.startswith(".") and name not in _SKIP
        )
        for name in sorted(names):
            if not name.endswith(".py") or name.startswith("."):
                continue
            files += 1
            relative = (Path(path) / name).relative_to(root).as_posix()
            if files > _MAX_PYTHON_FILES:
                raise InputError("more than 512 Python files; audit a smaller source directory")
            try:
                raw = _read_at(fd, name, MAX_CALLER_BYTES)
                size += len(raw)
                parsed, seen = scan_source(raw, import_package)
            except (InputError, OSError) as error:
                skipped.append(
                    {
                        "path": relative,
                        "reason": str(error)
                        if isinstance(error, InputError)
                        else "unreadable-or-unsafe-file",
                    }
                )
                continue
            if (
                size > _MAX_PYTHON_BYTES
                or len(calls) + len(parsed) > _MAX_CALLS
                or len(imports) + len(seen) > _MAX_IMPORTS
            ):
                raise InputError(
                    "repository scan exceeds source, call or import limits; select a smaller root"
                )
            digest.update(os.fsencode(relative) + b"\0" + sha256(raw).digest())
            calls.extend(parsed)
            locations.extend([relative] * len(parsed))
            imports.extend({"path": relative, **asdict(item)} for item in seen)
    report = check_call_sites(
        database, package, old, new, import_package, tuple(calls), digest.hexdigest()
    )
    findings = [
        {"path": path, **asdict(item)}
        for path, item in zip(locations, report.findings, strict=True)
    ]
    verdict = report.verdict
    if verdict == "binds-both" and (skipped or conflict):
        verdict = "inconclusive"
    return {
        **asdict(report),
        "source_tree_scan_sha256": report.source_sha256,
        "metadata": metadata,
        "baseline_metadata_conflict": conflict,
        "verdict": verdict,
        "files_considered": files,
        "skipped_files": skipped,
        "imports": imports,
        "findings": findings,
        "structural_changes": [
            {
                "symbol": item.symbol,
                "changes": [
                    asdict(change)
                    for change in structural_changes(item.symbol, item.before, item.after)
                ],
            }
            for item in report.declarations
        ],
    }


def format_report(report: dict[str, Any]) -> str:
    lines = [f"Upgrade audit: {report['verdict']} ({report['files_considered']} Python files)"]
    if report["baseline_metadata_conflict"]:
        lines.append("Baseline differs from observed lock or installed metadata.")
    for row in report["findings"]:
        call = row["call"]
        lines.append(
            f"{row['path']!r}:{call['line']}:{call['column']} "
            f"{call['symbol']} [{row['verdict']}] {row['reason']}"
        )
    for row in report["skipped_files"]:
        lines.append(f"{row['path']!r}: skipped ({row['reason']})")
    if report["declarations"]:
        lines.append("Use --json for exact before-and-after citations and structural changes.")
    return "\n".join(lines)
