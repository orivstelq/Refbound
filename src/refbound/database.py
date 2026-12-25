"""SQLite connection policy and transactional schema migrations."""

import base64
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import Literal

from refbound.inputs import RefboundError

APPLICATION_ID = 0x52454642  # ASCII REFB
MIGRATIONS = ("001.sql", "002.sql")
BASE_SCHEMA_VERSION = 1
SCHEMA_VERSION = len(MIGRATIONS)
_BASE_TABLES = {
    "repositories",
    "snapshots",
    "version_bindings",
    "source_files",
    "headings",
    "chunks",
    "occurrences",
    "occurrence_fts",
    "representations",
    "embeddings",
    "vector_entries",
    "vector_coverage",
}
_API_TABLES = {"api_snapshots", "api_files", "api_symbols", "api_locations"}
BUSY_SECONDS = 2.0


def _load_vec(db: sqlite3.Connection) -> None:
    suffix = {"darwin": "dylib", "win32": "dll"}.get(sys.platform, "so")
    try:
        package = distribution("sqlite-vec")
    except PackageNotFoundError as error:
        raise RefboundError("sqlite-vec is missing; sync the locked environment") from error
    expected = f"sqlite_vec/vec0.{suffix}"
    for entry in package.files or ():
        if entry.as_posix() == expected and entry.hash is not None and entry.hash.mode == "sha256":
            path = Path(entry.locate())
            if not path.is_absolute() or path.resolve() != path.parent.resolve() / path.name:
                break
            digest = base64.urlsafe_b64encode(sha256(path.read_bytes()).digest()).rstrip(b"=")
            if digest.decode("ascii") != entry.hash.value:
                break
            db.enable_load_extension(True)
            try:
                db.load_extension(str(path))
            finally:
                db.enable_load_extension(False)
            return
    raise RefboundError("sqlite-vec bundled extension failed wheel path or digest verification")


def schema_version(db: sqlite3.Connection) -> int:
    version: int = db.execute("PRAGMA user_version").fetchone()[0]
    app_id: int = db.execute("PRAGMA application_id").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RefboundError(f"database schema {version} is newer than supported {SCHEMA_VERSION}")
    if version < 0 or (app_id != APPLICATION_ID and (app_id != 0 or version != 0)):
        raise RefboundError("database is not a supported Refbound store")
    if version == 0 and (
        app_id != 0 or db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
    ):
        raise RefboundError("unversioned database is not empty; select a new database path")
    if version == 0:
        return version
    required = (*_BASE_TABLES, *_API_TABLES)
    placeholders = ",".join("?" for _ in required)
    tables = {
        name
        for (name,) in db.execute(
            f"SELECT name FROM sqlite_schema WHERE type = 'table' AND name IN ({placeholders})",
            required,
        )
    }
    if not _BASE_TABLES.issubset(tables):
        raise RefboundError("database is missing required Refbound base tables")
    api_tables = _API_TABLES & tables
    if version == 2 and api_tables != _API_TABLES:
        raise RefboundError("database claims a schema newer than supported by its existing tables")
    if version == 1 and api_tables:
        raise RefboundError("database API tables disagree with schema version 1")
    return version


@contextmanager
def connection(
    path: Path, mode: Literal["ro", "rw", "rwc"] = "ro", *, vectors: bool = True
) -> Iterator[sqlite3.Connection]:
    if not vectors and mode != "ro":
        raise ValueError("only read-only queries can omit the vector module")
    try:
        db = sqlite3.connect(
            path.resolve().as_uri() + f"?mode={mode}",
            uri=True,
            timeout=BUSY_SECONDS,
            autocommit=True,
        )
    except sqlite3.Error as error:
        raise RefboundError(
            f"cannot open database {str(path)!r}: {error}; check path or run init"
        ) from error
    try:
        db.execute("PRAGMA foreign_keys = ON")
        if db.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise RefboundError("SQLite foreign-key enforcement could not be enabled")
        db.execute("PRAGMA trusted_schema = OFF")
        # Read the migration state and catalog on the same committed snapshot.
        with transaction(db):
            version = schema_version(db)
        if mode != "rwc" and version < BASE_SCHEMA_VERSION:
            raise RefboundError(f"database schema {version} requires init before use")
        if vectors:
            _load_vec(db)
        if mode == "ro":
            db.execute("PRAGMA query_only = ON")
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db: sqlite3.Connection, *, write: bool = False) -> Iterator[None]:
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def require_write(db: sqlite3.Connection) -> None:
    if not db.in_transaction:
        raise RefboundError("storage mutation requires an explicit write transaction")


def check_database(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",):
        raise RefboundError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RefboundError("database contains invalid foreign-key relationships")


def _apply_sql(db: sqlite3.Connection, script: str) -> None:
    start = 0
    for end, char in enumerate(script, start=1):
        if char == ";" and sqlite3.complete_statement(script[start:end]):
            db.execute(script[start:end])
            start = end
    # execute accepts trailing comments, or a final statement without a semicolon.
    if script[start:].strip():
        db.execute(script[start:])


def migrate(db: sqlite3.Connection, target: int) -> None:
    require_write(db)
    version = schema_version(db)
    for number, name in enumerate(MIGRATIONS[version:target], start=version + 1):
        try:
            script = Path(__file__).with_name("migrations").joinpath(name).read_text("utf-8")
            _apply_sql(db, script)
            check_database(db)
            db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            db.execute(f"PRAGMA user_version = {number}")
        except (OSError, sqlite3.Error, RefboundError) as error:
            raise RefboundError(f"migration {name} failed: {error}") from error


def initialize(path: Path, *, api: bool = False) -> str:
    with connection(path, "rwc") as db:
        with transaction(db, write=True):
            migrate(db, SCHEMA_VERSION if api else BASE_SCHEMA_VERSION)
        # SQLite reports the effective journal mode. The setting is outside the transaction.
        mode: str = db.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        return mode
