"""Synthetic acceptance tests for the versioned evidence store."""

import sqlite3
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Event

import pytest

import refbound.database as database
import refbound.store as store
from refbound.database import APPLICATION_ID, connection, initialize, transaction
from refbound.git_source import Snapshot, prepare_snapshot
from refbound.inputs import InputError, Limits, RefboundError, exact_version
from refbound.store import ingest, inspect, list_versions, lookup_version
from refbound.vectors import (
    Representation,
    activate_partition,
    put_embedding,
    register_representation,
)

BODY = "Configure café with 東京.\r\n".encode()
SCOPE_SQL = """
    SELECT s.path, o.heading_text, o.chunk_sha256, o.text,
           substr(s.original, o.start_byte + 1, o.end_byte - o.start_byte)
    FROM occurrences o JOIN source_files s ON s.id = o.file_id
    WHERE o.snapshot_id = ? ORDER BY s.path, o.start_byte
"""


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        timeout=10,
        env={
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z",
        },
    )
    return result.stdout.decode().strip()


def make_repo(path: Path, *, sha256: bool = False) -> Path:
    path.mkdir()
    git(path, "init", "--initial-branch=main", f"--object-format={'sha256' if sha256 else 'sha1'}")
    git(path, "config", "user.name", "Synthetic Fixture")
    git(path, "config", "user.email", "fixture@example.invalid")
    git(path, "config", "core.autocrlf", "false")
    # Ingestion starts immediately after commit. Do not race detached Git
    # maintenance for the fixture's object directory.
    git(path, "config", "maintenance.auto", "false")
    return path


def commit(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def history(tmp_path: Path) -> tuple[Path, str, str]:
    repo = make_repo(tmp_path / "source")
    (repo / "docs").mkdir()
    (repo / "docs" / "a.md").write_bytes(b"# Old\r\n\r\n" + BODY)
    (repo / "docs" / "unchanged.markdown").write_bytes(b"# Other\r\n\r\n" + BODY)
    (repo / "removed.md").write_bytes(b"Old-only reference\n")
    (repo / "changed.md").write_bytes(b"Before the change\n")
    (repo / "ignored.mdx").write_bytes(b"Ignored extension\n")
    first = commit(repo, "first")
    git(repo, "tag", "-a", "-m", "first", "v1")
    (repo / "docs" / "a.md").rename(repo / "docs" / "renamed.md")
    (repo / "removed.md").unlink()
    (repo / "changed.md").write_bytes(
        b"After the change: configure configure configure. Wrong-version lure.\n"
    )
    second = commit(repo, "second")
    git(repo, "tag", "v2")
    return repo, first, second


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "index.sqlite"
    assert initialize(path) == "wal"
    return path


def index(
    path: Path, repo: Path, ref: str, version: str, package: str = "Example.Pkg"
) -> store.Binding:
    return ingest(path, repo, "fixture/docs", ref, package, version, Limits())


def test_version_membership_and_attribution(db_path: Path, history: tuple[Path, str, str]) -> None:
    repo, first, second = history
    old = index(db_path, repo, "v1", "1.0")
    new = index(db_path, repo, "refs/tags/v2", "2.0")
    shared = index(db_path, repo, "v1", "1.1")
    fork = ingest(db_path, repo, "fixture/other", first, "Another_Pkg", "3", Limits())

    assert (old.commit, new.commit) == (first, second)
    assert (old.requested_ref, old.source_ref, old.provenance) == (
        "v1",
        "refs/tags/v1",
        "local_git_assertion",
    )
    assert shared.snapshot_id == old.snapshot_id
    assert fork.snapshot_id != old.snapshot_id
    assert index(db_path, repo, first, "1.0.0") == old

    with connection(db_path) as db:
        assert lookup_version(db, "example_pkg", "1") == old
        assert lookup_version(db, "example-pkg", "1.0+unindexed") is None
        assert lookup_version(db, "another-pkg", "1.0") is None
        assert [(row.package, row.version) for row in list_versions(db)] == [
            ("another-pkg", "3"),
            ("example-pkg", "1.0"),
            ("example-pkg", "1.1"),
            ("example-pkg", "2.0"),
        ]
        body_hash = sha256(BODY).hexdigest()
        assert db.execute(
            "SELECT original FROM chunks WHERE sha256 = ?", (body_hash,)
        ).fetchall() == [(BODY,)]
        rows = [
            db.execute(SCOPE_SQL, (scope.snapshot_id,)).fetchall() for scope in (old, new, fork)
        ]
        assert [len(group) for group in rows] == [6, 5, 6]
        for group in rows:
            shared_rows = [
                (path, heading, quote)
                for path, heading, digest, _, quote in group
                if digest == body_hash
            ]
            assert {heading for _, heading, _ in shared_rows} == {"Old", "Other"}
            assert all(quote == BODY for _, _, quote in shared_rows)
        assert {row[0] for row in rows[0]} == {
            "docs/a.md",
            "docs/unchanged.markdown",
            "changed.md",
            "removed.md",
        }
        assert {row[0] for row in rows[1]} == {
            "docs/renamed.md",
            "docs/unchanged.markdown",
            "changed.md",
        }
        assert rows[0] == rows[2]
        assert any(row[3] == "Before the change" for row in rows[0])
        fts = """
            SELECT o.snapshot_id, f.text FROM occurrence_fts f
            JOIN occurrences o ON o.id = f.rowid WHERE occurrence_fts MATCH ?
        """
        assert {row[0] for row in db.execute(fts, ("configure",))} == {
            old.snapshot_id,
            new.snapshot_id,
            fork.snapshot_id,
        }
        matches = db.execute(
            fts + " AND o.snapshot_id = ? ORDER BY o.id", ("configure", old.snapshot_id)
        ).fetchall()
        assert matches == [(old.snapshot_id, BODY.decode().strip())] * 2
        assert (
            db.execute(fts + " AND o.snapshot_id = ?", ("lure", old.snapshot_id)).fetchall() == []
        )
        stats = inspect(db)
        assert len(stats.snapshots) == 3
        assert stats.distinct_chunks == 6
        assert stats.representations == stats.embeddings == stats.vector_partitions == 0

    with pytest.raises(RefboundError, match="already binds"):
        index(db_path, repo, second, "1")
    with pytest.raises(RefboundError, match="already binds"):
        ingest(db_path, repo, "fixture/other", first, "example-pkg", "1", Limits())


@pytest.mark.parametrize("version", ["1.*", ">=1", "1.0 || 2", "1.0+?", "1.0\n", ""])
def test_rejects_nonexact_versions(version: str) -> None:
    with pytest.raises(InputError, match="exact PEP 440"):
        exact_version("example", version)


def test_release_identity(db_path: Path, history: tuple[Path, str, str]) -> None:
    repo, _, _ = history
    supplied = (("v2.0RC1", "2.0rc1"), ("2.0-post2", "2.0.post2"), ("2.0+Local_2", "2.0+local.2"))
    for raw, normalized in supplied:
        binding = index(db_path, repo, "v2", raw)
        assert binding.version == normalized
        with connection(db_path) as db:
            assert lookup_version(db, "example-pkg", normalized) == binding
    with connection(db_path) as db:
        assert lookup_version(db, "example-pkg", "2.0") is None


def test_migration_failure_and_persistence(
    db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "failed.sqlite"
    apply_sql = database._apply_sql

    def interrupted(db: sqlite3.Connection, script: str) -> None:
        apply_sql(db, script)
        db.execute("INSERT INTO table_that_does_not_exist VALUES (1)")

    with monkeypatch.context() as patch:
        patch.setattr(database, "_apply_sql", interrupted)
        with pytest.raises(RefboundError, match="migration 001.sql failed"):
            initialize(path)

    with connection(path, "rwc") as db:
        assert db.execute("SELECT name FROM sqlite_schema").fetchall() == []
        assert db.execute("PRAGMA application_id").fetchone() == (0,)
        assert db.execute("PRAGMA user_version").fetchone() == (0,)
    assert initialize(path) == "wal"
    assert initialize(path) == "wal"
    with connection(path) as db:
        assert db.execute("PRAGMA application_id").fetchone() == (APPLICATION_ID,)
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert db.execute("PRAGMA busy_timeout").fetchone() == (2000,)
        assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError):
            db.execute("SELECT load_extension('unused')")
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("INSERT INTO repositories(repository_key) VALUES ('test/example')")
    with connection(db_path, "rw") as db:
        db.execute("PRAGMA user_version = 2")
    with pytest.raises(RefboundError, match="newer than supported"):
        initialize(db_path)


def test_unrelated_database_is_preserved(tmp_path: Path) -> None:
    path = tmp_path / "unrelated.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE unrelated(id INTEGER)")
    with pytest.raises(RefboundError, match="not empty"):
        initialize(path)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT name FROM sqlite_schema").fetchall() == [("unrelated",)]


def test_ingestion_rollback_and_foreign_keys(
    db_path: Path, history: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _, _ = history
    old = index(db_path, repo, "v1", "1")
    with connection(db_path) as db:
        before = inspect(db)
    validate = store._validate_snapshot

    def interrupted(db: sqlite3.Connection, snapshot_id: int) -> None:
        validate(db, snapshot_id)
        assert db.execute(
            "SELECT rowid FROM occurrence_fts WHERE occurrence_fts MATCH 'lure'"
        ).fetchone()
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(store, "_validate_snapshot", interrupted)
        with pytest.raises(KeyboardInterrupt):
            index(db_path, repo, "v2", "2")
    with connection(db_path, "rw") as db:
        assert inspect(db) == before
        assert list_versions(db) == [old]
        for statement in (
            "INSERT INTO snapshots(repository_id, commit_oid) "
            "VALUES (999, lower(hex(zeroblob(20))))",
            "INSERT INTO source_files(snapshot_id,path,blob_oid,sha256,original) "
            "VALUES (999,'x.md',lower(hex(zeroblob(20))),lower(hex(zeroblob(32))),x'')",
            "UPDATE occurrences SET snapshot_id = 999 WHERE id = 1",
            "UPDATE occurrences SET heading_id = 999 WHERE id = 1",
            "UPDATE occurrences SET heading_id = (SELECT MAX(id) FROM headings) WHERE id = 1",
        ):
            with (
                pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"),
                transaction(db, write=True),
            ):
                db.execute(statement)
    assert index(db_path, repo, "v2", "2").version == "2"


def test_readers_see_only_committed_snapshots(
    db_path: Path, history: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _, _ = history
    old = index(db_path, repo, "v1", "1")
    validate = store._validate_snapshot
    ready, resume = Event(), Event()

    def pause(db: sqlite3.Connection, snapshot_id: int) -> None:
        validate(db, snapshot_id)
        ready.set()
        assert resume.wait(10)

    monkeypatch.setattr(store, "_validate_snapshot", pause)
    with ThreadPoolExecutor(max_workers=1) as executor:
        writer = executor.submit(index, db_path, repo, "v2", "2")
        try:
            assert ready.wait(10)
            with connection(db_path) as reader, transaction(reader):
                assert list_versions(reader) == [old]
                assert reader.execute("SELECT count(*) FROM snapshots").fetchone() == (1,)
                assert (
                    reader.execute(
                        "SELECT rowid FROM occurrence_fts WHERE occurrence_fts MATCH 'lure'"
                    ).fetchall()
                    == []
                )
                resume.set()
                new = writer.result(timeout=10)
                assert list_versions(reader) == [old]
            with connection(db_path) as reader:
                assert list_versions(reader) == [old, new]
                assert reader.execute(
                    "SELECT snapshot_id FROM occurrence_fts WHERE occurrence_fts MATCH 'lure'"
                ).fetchall() == [(new.snapshot_id,)]
        finally:
            resume.set()


def test_chunk_collision_checks_bytes_before_reuse(
    db_path: Path, history: tuple[Path, str, str]
) -> None:
    repo, _, _ = history
    with connection(db_path, "rw") as db, transaction(db, write=True):
        db.execute("INSERT INTO chunks VALUES (?, ?)", (sha256(BODY).hexdigest(), b"wrong bytes"))
    with pytest.raises(RefboundError, match="collision or corrupt"):
        index(db_path, repo, "v1", "1")
    with connection(db_path) as db:
        assert list_versions(db) == []
        for table in (
            "snapshots",
            "repositories",
            "source_files",
            "headings",
            "occurrences",
            "occurrence_fts",
        ):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        assert db.execute("SELECT original FROM chunks").fetchall() == [(b"wrong bytes",)]


@pytest.mark.parametrize("corruption", ["missing", "orphan", "wrong-text", "wrong-snapshot"])
def test_fts_virtual_relationship_validation(
    db_path: Path, history: tuple[Path, str, str], corruption: str
) -> None:
    repo, _, _ = history
    index(db_path, repo, "v1", "1")
    statements = {
        "missing": "DELETE FROM occurrence_fts WHERE rowid = 1",
        "orphan": "INSERT INTO occurrence_fts(rowid, text, heading_text, snapshot_id) "
        "VALUES (99, 'orphan', '', 1)",
        "wrong-text": "UPDATE occurrence_fts SET text = 'incorrect' WHERE rowid = 1",
        "wrong-snapshot": "UPDATE occurrence_fts SET snapshot_id = 2 WHERE rowid = 1",
    }
    with connection(db_path, "rw") as db, transaction(db, write=True):
        db.execute(statements[corruption])
    with connection(db_path) as db, pytest.raises(RefboundError, match="FTS5"):
        inspect(db)


def synthetic_representation() -> Representation:
    digest = sha256(b"synthetic fixture").hexdigest()
    return Representation(
        kind="synthetic",
        model="fixture",
        model_revision="1",
        artifact="fixture",
        artifact_revision="1",
        weights_sha256=digest,
        tokenizer_sha256=digest,
        config_sha256=digest,
        preprocessing="fixture-v1",
        query_prefix="",
        document_prefix="",
        pooling="fixture",
        normalized=True,
        dimensions=2,
        dtype="float32",
        metric="l2",
    )


def test_vector_partition_rollback_reuse_and_integrity(
    db_path: Path, history: tuple[Path, str, str]
) -> None:
    repo, _, _ = history
    old = index(db_path, repo, "v1", "1")
    new = index(db_path, repo, "v2", "2")
    rep = synthetic_representation()
    shared_hash = sha256(BODY).hexdigest()
    left, right = struct.pack("=2f", 0, 1), struct.pack("=2f", 1, 0)
    with connection(db_path, "rw") as db:
        assert rep.fingerprint() != replace(rep, query_prefix="question").fingerprint()
        assert rep.fingerprint() != replace(rep, kind="model").fingerprint()
        with pytest.raises(RefboundError, match="missing embeddings"), transaction(db, write=True):
            rep_id = register_representation(db, rep)
            chunks = [
                row[0]
                for row in db.execute(
                    "SELECT DISTINCT chunk_sha256 FROM occurrences "
                    "WHERE snapshot_id = ? ORDER BY 1",
                    (old.snapshot_id,),
                )
            ]
            for chunk in chunks[:-1]:
                put_embedding(db, rep_id, chunk, left)
            activate_partition(db, rep_id, old.snapshot_id)
        assert (
            db.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'vec_r_*'").fetchall() == []
        )
        assert inspect(db).representations == inspect(db).embeddings == 0
        with transaction(db, write=True):
            rep_id = register_representation(db, rep)
            other = register_representation(db, replace(rep, dimensions=3, metric="cosine"))
            assert rep_id != other
            assert register_representation(db, rep) == rep_id
            for (chunk,) in db.execute("SELECT sha256 FROM chunks ORDER BY sha256"):
                put_embedding(db, rep_id, chunk, left if chunk in chunks else right)
            put_embedding(db, rep_id, shared_hash, left)
            with pytest.raises(RefboundError, match="conflict"):
                put_embedding(db, rep_id, shared_hash, right)
            with pytest.raises(RefboundError, match="non-finite"):
                put_embedding(db, rep_id, shared_hash, struct.pack("=2f", float("nan"), 1))
            activate_partition(db, rep_id, old.snapshot_id)
        with pytest.raises(RuntimeError, match="interrupt"), transaction(db, write=True):
            activate_partition(db, rep_id, new.snapshot_id)
            assert db.execute("SELECT count(*) FROM vector_coverage").fetchone() == (2,)
            raise RuntimeError("interrupt")
        with connection(db_path) as reader:
            assert inspect(reader).vector_partitions == 1
        with transaction(db, write=True):
            activate_partition(db, rep_id, new.snapshot_id)
            activate_partition(db, rep_id, new.snapshot_id)

    with connection(db_path, "rw") as db:
        stats = inspect(db)
        assert stats.representations == 2 and stats.embeddings == stats.distinct_chunks
        assert stats.vector_partitions == 2
        assert (
            db.execute("SELECT kind, dtype FROM representations ORDER BY id").fetchall()
            == [("synthetic", "float32")] * 2
        )
        assert db.execute(
            "SELECT snapshot_id FROM vector_entries WHERE chunk_sha256 = ? ORDER BY snapshot_id",
            (shared_hash,),
        ).fetchall() == [(old.snapshot_id,), (new.snapshot_id,)]
        distances = db.execute(
            f"SELECT snapshot_id, distance FROM vec_r_{rep_id} "
            "WHERE embedding MATCH ? AND k = 1 AND snapshot_id = ? ORDER BY distance",
            (right, old.snapshot_id),
        ).fetchall()
        assert distances == [(old.snapshot_id, pytest.approx(2**0.5))]
        with transaction(db, write=True):
            db.execute(
                f"INSERT INTO vec_r_{rep_id}(rowid, embedding, snapshot_id) VALUES (999, ?, 999)",
                (left,),
            )
        with pytest.raises(RefboundError, match="unmapped or unpublished"):
            inspect(db)


def test_source_preparation_precedes_database_write(
    db_path: Path, history: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _, _ = history

    def prepare(path: Path, ref: str, limits: Limits, sources: tuple[str, ...] = ()) -> Snapshot:
        with connection(db_path, "rw") as db, transaction(db, write=True):
            assert db.in_transaction
        return prepare_snapshot(path, ref, limits, sources)

    monkeypatch.setattr(store, "prepare_snapshot", prepare)
    assert index(db_path, repo, "v1", "1").version == "1"
