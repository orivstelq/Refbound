"""Managed public pins. Stage changes privately, then publish through SQLite backup."""

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from refbound.api_store import build_api
from refbound.database import connection, initialize, transaction
from refbound.git_source import read_snapshot
from refbound.inputs import InputError, Limits, RefboundError
from refbound.registry import Library, Release, add_snapshot, get_release
from refbound.store import Binding, inspect, list_versions, lookup_version
from refbound.vectors import _table

_PATH = "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"
_CAP = 256 * 1024**2


def home() -> Path:
    root = Path(
        os.environ.get("REFBOUND_HOME")
        or (
            Path.home()
            / (
                "Library/Application Support/Refbound"
                if sys.platform == "darwin"
                else ".local/share/refbound"
            )
        )
    )
    if not root.is_absolute() or root.is_symlink():
        raise InputError("REFBOUND_HOME must be an absolute, private directory")
    return root


def database() -> Path:
    index = home() / "library.sqlite3"
    if index.is_symlink():
        raise InputError("managed database cannot be a symbolic link")
    return index


def parse_pin(value: str) -> tuple[Library, Release]:
    name, sep, version = value.partition("@")
    if not sep or not version:
        raise InputError("choose an exact pin, e.g. httpx@0.28.1. See refbound catalog")
    return get_release(name, version)


def selected() -> str:
    path = home() / "active"
    if not path.exists():
        return ""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 512:
        raise InputError("invalid selection file. Run refbound use LIBRARY@VERSION")
    return path.read_text().strip()


def require(value: str) -> Binding:
    lib, rel = parse_pin(value)
    if database().exists():
        with connection(database(), vectors=False) as db:
            b = lookup_version(db, lib.package, rel.version)
            if b and (b.repository, b.commit) == (lib.repository, rel.commit):
                return b
    raise InputError(f"missing exact snapshot. Run refbound add {value}")


def inventory() -> list[Binding]:
    if not database().exists():
        return []
    with connection(database(), vectors=False) as db:
        return list_versions(db)


def select(value: str) -> None:
    if value:
        binding = require(value)
        value = f"{binding.package}@{binding.version}"
    with TemporaryDirectory(dir=home()) as tmp:
        path = Path(tmp) / "active"
        path.write_text(value)
        path.replace(home() / "active")


def _fetch(repo: Path, lib: Library, rel: Release) -> None:
    # Only constants from the shipped catalogue reach Git. No ambient Git settings,
    # project metadata, credentials, helper prompts, checkout, submodules or hooks.
    git = shutil.which("git", path=_PATH)
    if not git:
        raise RefboundError("install Git in a standard system location and retry")
    env = {
        "PATH": _PATH,
        "HOME": str(repo.parent),
        "LC_ALL": "C",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ALLOW_PROTOCOL": "https",
    }
    base = [
        git,
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "credential.helper=",
        "-c",
        "http.followRedirects=false",
        "-c",
        "fetch.fsckObjects=true",
        "-c",
        "maintenance.auto=false",
    ]
    repo.mkdir()
    for cmd in (
        ["init", "--bare", "--template="],
        [
            "fetch",
            "--no-tags",
            "--depth=1",
            "--no-recurse-submodules",
            f"https://github.com/{lib.repository}.git",
            rel.commit,
        ],
    ):
        start = time.monotonic()
        proc = subprocess.Popen(
            [*base, *cmd],
            cwd=repo,
            env=env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            while True:
                if time.monotonic() - start > 120:
                    raise RefboundError("Git time limit exceeded. Retry add on a faster connection")
                files = 0
                size = 0
                for f in repo.rglob("*"):
                    files += 1
                    try:
                        size += f.lstat().st_size
                    except FileNotFoundError:
                        continue
                    if size > _CAP or files > 4096:
                        raise RefboundError("Git transfer exceeded the local snapshot budget")
                if proc.poll() is not None:
                    break
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        if proc.returncode:
            raise RefboundError(
                f"Git {cmd[0]} failed for {lib.repository}. Check HTTPS access "
                "to github.com and retry. Offline indexes are unchanged"
            )


@contextmanager
def writer() -> Iterator[Path]:
    root = home()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
        raise InputError("workspace must be owned by you and not writable by others")
    fd = os.open(root / "writer.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RefboundError("workspace busy. Wait for the other command") from exc
        with TemporaryDirectory(prefix=".staging-", dir=root) as tmp:
            yield Path(tmp)
    finally:
        os.close(fd)


def _drop(path: Path, b: Binding) -> None:
    # Only managed indexes have one binding per immutable snapshot.
    sid = (b.snapshot_id,)
    with connection(path, "rw") as db, transaction(db, write=True):
        if db.execute(
            "SELECT count(*) FROM version_bindings WHERE snapshot_id=?", sid
        ).fetchone() != (1,):
            raise InputError("cannot remove a shared snapshot")
        for (rep,) in db.execute(
            "SELECT representation_id FROM vector_coverage WHERE snapshot_id=?", sid
        ).fetchall():
            db.execute(
                f"DELETE FROM {_table(rep)} WHERE rowid IN "
                "(SELECT id FROM vector_entries WHERE snapshot_id=?)",
                sid,
            )
        for table in (
            "vector_coverage",
            "vector_entries",
            "api_locations",
            "api_symbols",
            "api_files",
            "api_snapshots",
            "version_bindings",
            "occurrence_fts",
            "occurrences",
        ):
            db.execute(f"DELETE FROM {table} WHERE snapshot_id=?", sid)
        db.execute(
            "DELETE FROM headings WHERE file_id IN "
            "(SELECT id FROM source_files WHERE snapshot_id=?)",
            sid,
        )
        db.execute("DELETE FROM source_files WHERE snapshot_id=?", sid)
        db.execute("DELETE FROM snapshots WHERE id=?", sid)
        db.execute(
            "DELETE FROM embeddings WHERE chunk_sha256 NOT IN "
            "(SELECT chunk_sha256 FROM occurrences)"
        )
        db.execute("DELETE FROM chunks WHERE sha256 NOT IN (SELECT chunk_sha256 FROM occurrences)")
    with connection(path, "rw") as db:
        db.execute("VACUUM")


def index_pin(path: Path, repo: Path, lib: Library, rel: Release) -> Binding:
    license_file = read_snapshot(
        repo, rel.commit, Limits(), lambda _: {rel.license_path}, skip_links=True
    )
    if not license_file.blobs or not license_file.blobs[0].raw.strip():
        raise InputError("missing upstream license")
    binding = add_snapshot(path, repo, lib, rel, Limits())
    if (binding.commit, binding.repository) != (rel.commit, lib.repository):
        raise InputError("unexpected snapshot identity")
    if lib.api_import:
        build_api(path, lib.package, rel.version, repo, lib.api_import, repository=lib.repository)
    return binding


def change(value: str, action: str) -> str:
    lib, rel = parse_pin(value)
    with writer() as tmp:
        path = database()
        current = None
        if path.exists():
            with connection(path) as db:
                inspect(db)
                current = lookup_version(db, lib.package, rel.version)
        if current:
            require(value)
            if action == "add":
                select(value)
                return "cached"
        elif action != "add":
            raise InputError("pin not indexed. Use refbound add first")
        if shutil.disk_usage(tmp).free < 2 * _CAP + (
            path.stat().st_size * 2 if path.exists() else 0
        ):
            raise RefboundError("insufficient staging space. Check refbound setup")
        stage = tmp / "staged.sqlite3"
        initialize(stage, api=True)
        if path.exists():
            with connection(path) as source, connection(stage, "rw") as dest:
                source.backup(dest)
        if current:
            _drop(stage, current)
        if action != "remove":
            repo = tmp / "snapshot"
            _fetch(repo, lib, rel)
            index_pin(stage, repo, lib, rel)
        with connection(stage) as source:
            inspect(source)
            # The backup API commits atomically even with WAL readers such as MCP.
            if not path.exists():
                initialize(path, api=True)
            with connection(path, "rw") as dest:
                source.backup(dest)
        if action != "remove":
            select(value)
        elif selected() == f"{lib.package}@{rel.version}":
            select("")
        return "removed" if action == "remove" else "indexed"
