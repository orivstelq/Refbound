"""Compute FTS5 BM25 statistics from one bounded, exact snapshot."""

import sqlite3
from contextlib import closing
from time import monotonic

from refbound.inputs import RefboundError
from refbound.ranking import Match

MAX_OCCURRENCES = 4096
MAX_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 3.0


class ScopeBudgetExceeded(RefboundError):
    """The snapshot was too large to rank in full."""


def scoped_matches(
    source: sqlite3.Connection, snapshot: int, expression: str, limit: int
) -> list[Match]:
    if not expression:
        return []
    deadline = monotonic() + MAX_SECONDS
    budget_message = "exact-snapshot lexical ranking exceeded its work limit"
    if source.execute(
        "SELECT 1 FROM occurrences WHERE snapshot_id=? LIMIT 1 OFFSET ?",
        (snapshot, MAX_OCCURRENCES),
    ).fetchone():
        raise ScopeBudgetExceeded(budget_message)
    # The regular FTS index has corpus-wide ranking statistics. Only this local
    # table participates in bm25(). Never rank a prefix of an oversized snapshot.
    with closing(sqlite3.connect(":memory:")) as scratch:
        scratch.execute("PRAGMA temp_store=MEMORY")
        scratch.execute(
            "CREATE VIRTUAL TABLE scoped USING fts5(text, heading, digest UNINDEXED, "
            "path UNINDEXED, start_byte UNINDEXED)"
        )
        scratch.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
        total = 0
        try:
            rows = source.execute(
                """
                SELECT o.id, o.text, o.heading_text, o.chunk_sha256, s.path, o.start_byte,
                       s.snapshot_id = o.snapshot_id AND f.snapshot_id = o.snapshot_id
                       AND f.text = o.text AND f.heading_text = o.heading_text
                FROM occurrences o
                LEFT JOIN source_files s ON s.id = o.file_id
                LEFT JOIN occurrence_fts f ON f.rowid = o.id
                WHERE o.snapshot_id = ?
                LIMIT ?
                """,
                (snapshot, MAX_OCCURRENCES + 1),
            )
            for count, (rowid, text, heading, digest, path, start, valid) in enumerate(rows, 1):
                if valid != 1 or not isinstance(digest, str) or len(digest) != 64:
                    raise sqlite3.IntegrityError("invalid scoped FTS occurrence membership")
                total += len(text.encode()) + len(heading.encode()) + len(path.encode())
                if count > MAX_OCCURRENCES or total > MAX_BYTES or monotonic() >= deadline:
                    raise ScopeBudgetExceeded(budget_message)
                scratch.execute(
                    "INSERT INTO scoped(rowid,text,heading,digest,path,start_byte) "
                    "VALUES (?,?,?,?,?,?)",
                    (rowid, text, heading, digest, path, start),
                )
            matches: dict[str, Match] = {}
            for digest, occurrence, score in scratch.execute(
                """
                SELECT digest, rowid, bm25(scoped, 1.0, 2.0) FROM scoped
                WHERE scoped MATCH ?
                ORDER BY 3, digest, path COLLATE BINARY, start_byte
                """,
                (expression,),
            ):
                matches.setdefault(digest, Match(digest, score, occurrence))
                if len(matches) == limit:
                    break
            return list(matches.values())
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT and monotonic() >= deadline:
                raise ScopeBudgetExceeded(budget_message) from error
            raise
