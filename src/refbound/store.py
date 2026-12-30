"""Publish source occurrences and resolve exact bindings."""

import json
import re
import sqlite3
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

from refbound.database import check_database, connection, schema_version, transaction
from refbound.git_source import Snapshot, git_object_digest, prepare_snapshot, safe_source_path
from refbound.inputs import (
    InputError,
    Limits,
    PackageVersion,
    RefboundError,
    exact_version,
    repository_key,
)
from refbound.markdown import Document, line_offsets, parse_document, retrieval_text

if TYPE_CHECKING:
    from refbound.api_store import BuildResult


@dataclass(frozen=True)
class Binding:
    package: str
    version: str
    snapshot_id: int
    repository: str
    commit: str
    requested_ref: str
    source_ref: str
    provenance: str


@dataclass(frozen=True)
class SnapshotStats:
    snapshot_id: int
    repository: str
    commit: str
    files: int
    source_bytes: int
    occurrences: int
    distinct_chunks: int


@dataclass(frozen=True)
class Inventory:
    schema_version: int
    journal_mode: str
    snapshots: list[SnapshotStats]
    distinct_chunks: int
    representations: int
    embeddings: int
    vector_partitions: int
    api_snapshots: tuple["BuildResult", ...] = ()


_BINDINGS = """
    SELECT b.package, b.version, b.snapshot_id, r.repository_key, s.commit_oid,
           b.requested_ref, b.source_ref, b.provenance, b.version_key
    FROM version_bindings b
    JOIN snapshots s ON s.id = b.snapshot_id
    JOIN repositories r ON r.id = s.repository_id
"""


def _validate_version_key(package: str, version: str, key: str) -> None:
    try:
        canonical = exact_version(package, version)
    except (InputError, TypeError) as error:
        raise RefboundError("database contains an invalid version binding") from error
    if (canonical.package, canonical.version, canonical.version_key) != (package, version, key):
        raise RefboundError("database contains a noncanonical version binding")


def _checked_binding(row: tuple[Any, ...]) -> Binding:
    binding = Binding(*row[:-1])
    _validate_version_key(binding.package, binding.version, row[-1])
    repository_key(binding.repository)
    if binding.provenance != "local_git_assertion" or not re.fullmatch(
        r"(?:[0-9a-f]{40}|[0-9a-f]{64})", binding.commit
    ):
        raise RefboundError("database contains invalid snapshot provenance")
    return binding


def lookup_version(db: sqlite3.Connection, package: str, version: str) -> Binding | None:
    target = exact_version(package, version)
    row = db.execute(
        _BINDINGS + "WHERE b.package = ? AND b.version_key = ?",
        (target.package, target.version_key),
    ).fetchone()
    return _checked_binding(row) if row else None


def list_versions(
    db: sqlite3.Connection,
    *,
    package: str | None = None,
    after: tuple[str, str] = ("", ""),
    limit: int = -1,
) -> list[Binding]:
    # Use the binding key for continuation so pagination never scans an unbounded offset.
    scope = "AND b.package = ? " if package is not None else ""
    args = (*after, package, limit) if package is not None else (*after, limit)
    statement = (
        _BINDINGS
        + "WHERE (b.package, b.version_key) > (?, ?) "
        + scope
        + "ORDER BY b.package, b.version_key LIMIT ?"
    )
    return [_checked_binding(row) for row in db.execute(statement, args)]


def _insert_document(db: sqlite3.Connection, snapshot_id: int, document: Document) -> None:
    file_id = db.execute(
        """
        INSERT INTO source_files(snapshot_id, path, blob_oid, sha256, original)
        VALUES (?, ?, ?, ?, ?) RETURNING id
        """,
        (snapshot_id, document.path, document.blob_oid, document.sha256, document.raw),
    ).fetchone()[0]
    headings: list[tuple[int, str]] = []
    for heading in document.headings:
        parent_id, prefix = headings[heading.parent] if heading.parent is not None else (None, "")
        heading_id = db.execute(
            """
            INSERT INTO headings(file_id, parent_id, level, title, line)
            VALUES (?, ?, ?, ?, ?) RETURNING id
            """,
            (file_id, parent_id, heading.level, heading.title, heading.line),
        ).fetchone()[0]
        # Keep full titles in headings. Bound the derived FTS copy per hierarchy level.
        headings.append((heading_id, _breadcrumb(prefix, heading.title)))

    for chunk in document.chunks:
        original = document.raw[chunk.start_byte : chunk.end_byte]
        existing = db.execute(
            "SELECT original FROM chunks WHERE sha256 = ?", (chunk.sha256,)
        ).fetchone()
        if existing is None:
            db.execute("INSERT INTO chunks VALUES (?, ?)", (chunk.sha256, original))
        elif existing[0] != original:
            raise RefboundError(f"chunk SHA-256 collision or corrupt content in {document.path!r}")
        heading_id, breadcrumb = (
            headings[chunk.heading] if chunk.heading is not None else (None, "")
        )
        occurrence_id = db.execute(
            """
            INSERT INTO occurrences(
                snapshot_id, file_id, chunk_sha256, heading_id, start_byte, end_byte,
                start_line, end_line, text, heading_text
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
            """,
            (
                snapshot_id,
                file_id,
                chunk.sha256,
                heading_id,
                chunk.start_byte,
                chunk.end_byte,
                chunk.start_line,
                chunk.end_line,
                chunk.text,
                breadcrumb,
            ),
        ).fetchone()[0]
        db.execute(
            """
            INSERT INTO occurrence_fts(rowid, text, heading_text, snapshot_id)
            SELECT id, text, heading_text, snapshot_id FROM occurrences WHERE id = ?
            """,
            (occurrence_id,),
        )


def _breadcrumb(prefix: str, title: str) -> str:
    return f"{prefix}\n{title[:128]}" if prefix else title[:128]


def _validate_snapshot(db: sqlite3.Connection, snapshot_id: int) -> None:
    commit = db.execute("SELECT commit_oid FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()[
        0
    ]
    algorithm = "sha256" if len(commit) == 64 else "sha1"
    for file_id, path, raw, digest, blob in db.execute(
        "SELECT id, path, original, sha256, blob_oid FROM source_files WHERE snapshot_id = ?",
        (snapshot_id,),
    ):
        if sha256(raw).hexdigest() != digest or git_object_digest(algorithm, "blob", raw) != blob:
            raise RefboundError(f"source digest mismatch for {path!r}")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise RefboundError(f"invalid stored UTF-8 for {path!r}") from error
        offsets = line_offsets(raw)
        heading_stack: list[tuple[int, int, str]] = []
        headings: dict[int, tuple[int, str]] = {}
        for row_id, parent, level, title, line in db.execute(
            "SELECT id, parent_id, level, title, line FROM headings "
            "WHERE file_id = ? ORDER BY line",
            (file_id,),
        ):
            while heading_stack and heading_stack[-1][1] >= level:
                heading_stack.pop()
            parent_id, _, prefix = heading_stack[-1] if heading_stack else (None, 0, "")
            if parent != parent_id or not 1 <= line < len(offsets):
                raise RefboundError(f"invalid stored heading hierarchy in {path!r}")
            breadcrumb = _breadcrumb(prefix, title)
            headings[row_id] = (line, breadcrumb)
            heading_stack.append((row_id, level, breadcrumb))

        previous_end = 0
        for row in db.execute(
            """
            SELECT o.start_byte, o.end_byte, o.start_line, o.end_line, c.original, c.sha256,
                   o.heading_id, o.text, o.heading_text, f.text, f.heading_text, f.snapshot_id,
                   (SELECT h.id FROM headings h
                    WHERE h.file_id = o.file_id AND h.line <= o.start_line
                    ORDER BY h.line DESC LIMIT 1)
            FROM occurrences o JOIN chunks c ON c.sha256 = o.chunk_sha256
            LEFT JOIN occurrence_fts f ON f.rowid = o.id
            WHERE o.file_id = ? ORDER BY o.start_byte
            """,
            (file_id,),
        ):
            start, end, first, last, original, chunk_digest, heading_id, body, heading, *index = row
            fts_body, fts_heading, fts_snapshot, nearest_heading = index
            heading_line, breadcrumb = headings.get(heading_id, (0, ""))
            if (
                not previous_end <= start < end <= len(raw)
                or not 1 <= first <= last < len(offsets)
                or (start, end) != (offsets[first - 1], offsets[last])
                or raw[start:end] != original
                or sha256(original).hexdigest() != chunk_digest
                or heading_line > first
                or heading_id != nearest_heading
                or heading != breadcrumb
                or body != retrieval_text(original)
            ):
                raise RefboundError(f"invalid occurrence provenance in {path!r} at byte {start}")
            if (fts_body, fts_heading, fts_snapshot) != (body, heading, snapshot_id):
                raise RefboundError(f"FTS5 occurrence mismatch in {path!r} at byte {start}")
            previous_end = end


def publish_snapshot(
    db: sqlite3.Connection,
    repository: str,
    target: PackageVersion,
    requested_ref: str,
    prepared: Snapshot,
    *,
    check_paths: bool = False,
) -> Binding:
    def confirm_paths(snapshot_id: int) -> None:
        if not check_paths:
            return
        indexed = {
            row[0]
            for row in db.execute(
                "SELECT path FROM source_files WHERE snapshot_id = ?", (snapshot_id,)
            )
        }
        if indexed != {document.path for document in prepared.documents}:
            raise RefboundError(
                "the stored snapshot has different documentation paths; use a new index"
            )

    with transaction(db, write=True):
        bound = lookup_version(db, target.package, target.version)
        if bound is not None:
            if (bound.repository, bound.commit) != (repository, prepared.commit):
                raise RefboundError(
                    f"{bound.package} {bound.version} already binds to "
                    f"{bound.repository}@{bound.commit}"
                )
            confirm_paths(bound.snapshot_id)
            return bound

        db.execute(
            "INSERT INTO repositories(repository_key) VALUES (?) ON CONFLICT DO NOTHING",
            (repository,),
        )
        repository_id = db.execute(
            "SELECT id FROM repositories WHERE repository_key = ?", (repository,)
        ).fetchone()[0]
        row = db.execute(
            "SELECT id FROM snapshots WHERE repository_id = ? AND commit_oid = ?",
            (repository_id, prepared.commit),
        ).fetchone()
        if row is None:
            snapshot_id = db.execute(
                "INSERT INTO snapshots(repository_id, commit_oid) VALUES (?, ?) RETURNING id",
                (repository_id, prepared.commit),
            ).fetchone()[0]
            for document in prepared.documents:
                _insert_document(db, snapshot_id, document)
        else:
            snapshot_id = row[0]
            confirm_paths(snapshot_id)
        _validate_snapshot(db, snapshot_id)
        db.execute(
            """
            INSERT INTO version_bindings(
                package, version_key, version, snapshot_id, requested_ref, source_ref, provenance
            ) VALUES (?, ?, ?, ?, ?, ?, 'local_git_assertion')
            """,
            (
                target.package,
                target.version_key,
                target.version,
                snapshot_id,
                requested_ref,
                prepared.source_ref,
            ),
        )
        return Binding(
            target.package,
            target.version,
            snapshot_id,
            repository,
            prepared.commit,
            requested_ref,
            prepared.source_ref,
            "local_git_assertion",
        )


def ingest(
    database: Path,
    repo: Path,
    repository: str,
    ref: str,
    package: str,
    version: str,
    limits: Limits,
    *,
    sources: tuple[str, ...] = (),
) -> Binding:
    identity = repository_key(repository)
    target = exact_version(package, version)
    # Git reads and documentation parsing finish before any write lock is acquired.
    prepared = prepare_snapshot(repo, ref, limits, sources)
    with connection(database, "rw") as db:
        return publish_snapshot(db, identity, target, ref, prepared, check_paths=bool(sources))


def inspect(db: sqlite3.Connection) -> Inventory:
    from refbound.api_store import api_inventory
    from refbound.vectors import validate_vectors

    with transaction(db):
        check_database(db)
        if db.execute(
            """
            SELECT 1 FROM occurrence_fts f
            LEFT JOIN occurrences o ON o.id = f.rowid WHERE o.id IS NULL LIMIT 1
            """
        ).fetchone():
            raise RefboundError("FTS5 contains an orphan occurrence row")
        if db.execute(
            """
            SELECT 1 FROM snapshots s WHERE NOT EXISTS (
                SELECT 1 FROM version_bindings b WHERE b.snapshot_id = s.id
            ) LIMIT 1
            """
        ).fetchone():
            raise RefboundError("database contains an unpublished snapshot")
        if db.execute(
            """
            SELECT 1 FROM chunks c WHERE NOT EXISTS (
                SELECT 1 FROM occurrences o WHERE o.chunk_sha256 = c.sha256
            ) LIMIT 1
            """
        ).fetchone():
            raise RefboundError("database contains a chunk without an occurrence")
        for package, version, key in db.execute(
            "SELECT package, version, version_key FROM version_bindings"
        ):
            _validate_version_key(package, version, key)
        validate_vectors(db)
        stats = []
        for snapshot_id, repository, commit in db.execute(
            """
            SELECT s.id, r.repository_key, s.commit_oid
            FROM snapshots s JOIN repositories r ON r.id = s.repository_id
            ORDER BY r.repository_key, s.commit_oid
            """
        ):
            try:
                repository_key(repository)
            except InputError as error:
                raise RefboundError("database contains an invalid repository identity") from error
            _validate_snapshot(db, snapshot_id)
            files, size = db.execute(
                "SELECT count(*), coalesce(sum(length(original)), 0) "
                "FROM source_files WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
            occurrences, distinct_chunks = db.execute(
                "SELECT count(*), count(DISTINCT chunk_sha256) "
                "FROM occurrences WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
            stats.append(
                SnapshotStats(
                    snapshot_id, repository, commit, files, size, occurrences, distinct_chunks
                )
            )

        mode = db.execute("PRAGMA journal_mode").fetchone()[0]
        counts = db.execute(
            """
            SELECT (SELECT count(*) FROM chunks), (SELECT count(*) FROM representations),
                   (SELECT count(*) FROM embeddings), (SELECT count(*) FROM vector_coverage)
            """
        ).fetchone()
        chunks, representations, embeddings, partitions = counts
        return Inventory(
            schema_version(db),
            mode,
            stats,
            chunks,
            representations,
            embeddings,
            partitions,
            api_inventory(db),
        )


@dataclass(frozen=True)
class SourceHeading:
    title: str
    level: int
    line: int


@dataclass(frozen=True)
class CitationReference:
    package: str
    version: str
    repository: str
    commit: str
    chunk_sha256: str
    source_path: str
    source_sha256: str
    start_byte: int
    end_byte: int
    start_line: int
    end_line: int
    reference_id: str = ""

    def fingerprint(self) -> str:
        fields = asdict(self)
        del fields["reference_id"]
        payload = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return "refbound:c1:" + sha256(payload.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Citation:
    source_path: str
    source_sha256: str
    headings: tuple[SourceHeading, ...]
    start_byte: int
    end_byte: int
    start_line: int
    end_line: int
    quote: str
    citation_status: str = "verified"
    reference: CitationReference | None = None


def citations(
    db: sqlite3.Connection,
    scope: Binding,
    digest: str,
    limit: int,
    preferred: int | None,
    *,
    verify_headings: bool = False,
) -> tuple[int, tuple[Citation, ...]]:
    """Validate and reconstruct the returned occurrences from original source bytes."""
    count = db.execute(
        "SELECT count(*) FROM occurrences WHERE snapshot_id = ? AND chunk_sha256 = ?",
        (scope.snapshot_id, digest),
    ).fetchone()[0]
    algorithm = "sha256" if len(scope.commit) == 64 else "sha1"
    retrieved: list[Citation] = []
    for row in db.execute(
        """
        SELECT o.file_id, o.heading_id, o.start_byte, o.end_byte, o.start_line, o.end_line,
               o.heading_text, o.text, f.snapshot_id, f.path, f.original, f.sha256, f.blob_oid,
               c.original, o.id
        FROM occurrences o
        LEFT JOIN source_files f ON f.id = o.file_id
        LEFT JOIN chunks c ON c.sha256 = o.chunk_sha256
        WHERE o.snapshot_id = ? AND o.chunk_sha256 = ?
        ORDER BY (o.id IS NOT ?) ASC, f.path COLLATE BINARY, o.start_byte
        LIMIT ?
        """,
        (scope.snapshot_id, digest, preferred, limit),
    ):
        file_id, heading_id, start, end, first, last, heading_text, text = row[:8]
        file_snapshot, path, raw, file_digest, blob_oid, chunk, occurrence_id = row[8:]
        if (
            file_snapshot != scope.snapshot_id
            or not isinstance(path, str)
            or not safe_source_path(path)
            or not isinstance(raw, bytes)
            or not isinstance(chunk, bytes)
            or not 0 <= start < end <= len(raw)
            or len(raw) > Limits().file_bytes
            or len(chunk) > Limits().chunk_bytes
            or sha256(raw).hexdigest() != file_digest
            or git_object_digest(algorithm, "blob", raw) != blob_oid
            or raw[start:end] != chunk
            or sha256(chunk).hexdigest() != digest
        ):
            raise RefboundError("invalid source membership, digest, or byte span")
        offsets = line_offsets(raw)
        if not 1 <= first <= last < len(offsets) or (start, end) != (
            offsets[first - 1],
            offsets[last],
        ):
            raise RefboundError("invalid source line span")
        chain = _citation_headings(db, file_id, heading_id, first, len(offsets))
        if verify_headings:
            limits = Limits()
            document = parse_document(path, blob_oid, raw, limits, limits.chunks)
            source_chain: list[SourceHeading] = []
            for item in document.headings:
                if item.line > first:
                    break
                while source_chain and source_chain[-1].level >= item.level:
                    source_chain.pop()
                source_chain.append(SourceHeading(item.title, item.level, item.line))
            if chain != tuple(source_chain):
                raise RefboundError("indexed headings differ from verified documentation source")
        expected_heading = ""
        for heading in chain:
            expected_heading = _breadcrumb(expected_heading, heading.title)
        if expected_heading != heading_text or text != retrieval_text(chunk):
            raise RefboundError("retrieval text disagrees with source provenance")
        if preferred == occurrence_id and not retrieved:
            preferred = None
        ref = CitationReference(
            scope.package,
            exact_version(scope.package, scope.version).version_key,
            scope.repository,
            scope.commit,
            digest,
            path,
            file_digest,
            start,
            end,
            first,
            last,
        )
        ref = replace(ref, reference_id=ref.fingerprint())
        retrieved.append(
            Citation(
                path,
                file_digest,
                chain,
                start,
                end,
                first,
                last,
                chunk.decode("utf-8"),
                reference=ref,
            )
        )
    if not retrieved or preferred is not None:
        raise RefboundError("ranked chunk has no matching source occurrence")
    return count, tuple(retrieved)


def verify_citation(
    database: Path, package: str, version: str, ref: CitationReference, quote: str
) -> Citation:
    """Look up one logical reference and run the same validation as retrieval."""
    target = exact_version(package, version)
    if (
        not all(
            isinstance(value, str)
            for value in (
                ref.package,
                ref.version,
                ref.repository,
                ref.commit,
                ref.source_path,
                ref.source_sha256,
                ref.chunk_sha256,
                ref.reference_id,
                quote,
            )
        )
        or (ref.package, ref.version) != (target.package, target.version_key)
        or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", ref.commit)
        or not re.fullmatch(r"[a-f0-9]{64}", ref.chunk_sha256)
        or not re.fullmatch(r"[a-f0-9]{64}", ref.source_sha256)
        or not safe_source_path(ref.source_path)
        or len(ref.repository) > 161
        or len(quote.encode("utf-8")) > Limits().chunk_bytes
        or any(
            type(value) is not int
            for value in (
                ref.start_byte,
                ref.end_byte,
                ref.start_line,
                ref.end_line,
            )
        )
        or not 0 <= ref.start_byte < ref.end_byte <= Limits().file_bytes
        or not 1 <= ref.start_line <= ref.end_line <= Limits().file_bytes
        or ref.reference_id != ref.fingerprint()
    ):
        raise RefboundError(
            "citation reference fields, requested version, or reference ID disagree"
        )

    with connection(database) as db, transaction(db):
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * 1024 * 1024)
        scope = lookup_version(db, target.package, target.version)
        if scope is None or (scope.repository, scope.commit) != (ref.repository, ref.commit):
            raise RefboundError("citation snapshot is missing or mismatches the requested binding")
        row = db.execute(
            """
            SELECT o.id FROM source_files s JOIN occurrences o ON o.file_id = s.id
            WHERE s.snapshot_id = ? AND o.snapshot_id = ? AND s.path = ?
              AND o.start_byte = ? AND o.chunk_sha256 = ?
            """,
            (
                scope.snapshot_id,
                scope.snapshot_id,
                ref.source_path,
                ref.start_byte,
                ref.chunk_sha256,
            ),
        ).fetchone()
        if row is None:
            raise RefboundError("citation occurrence is missing from the requested snapshot")
        _, (verified,) = citations(db, scope, ref.chunk_sha256, 1, row[0], verify_headings=True)
        if verified.reference != ref or verified.quote != quote:
            raise RefboundError(
                "citation fields or verbatim quote differ from the committed source"
            )
        return verified


def _citation_headings(
    db: sqlite3.Connection, file_id: int, heading_id: int | None, line: int, offset_count: int
) -> tuple[SourceHeading, ...]:
    nearest = db.execute(
        "SELECT id FROM headings WHERE file_id = ? AND line <= ? ORDER BY line DESC LIMIT 1",
        (file_id, line),
    ).fetchone()
    if heading_id != (nearest[0] if nearest else None):
        raise RefboundError("invalid source heading attribution")
    chain = []
    level = 7
    while heading_id is not None:
        row = db.execute(
            "SELECT title, level, line, parent_id FROM headings WHERE file_id = ? AND id = ?",
            (file_id, heading_id),
        ).fetchone()
        if row is None or not 1 <= row[1] < level or not 1 <= row[2] <= line < offset_count:
            raise RefboundError("invalid source heading hierarchy")
        title, level, line, heading_id = row
        chain.append(SourceHeading(title, level, line))
        line -= 1
    return tuple(reversed(chain))
