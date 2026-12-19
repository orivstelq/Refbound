"""Public synthetic development probe. Run with the project's locked Python environment."""

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import struct
import subprocess
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from packaging.version import Version

from refbound.database import initialize
from refbound.embeddings import Embedded
from refbound.inputs import Limits
from refbound.materialize import materialize
from refbound.retrieval import Mode, query
from refbound.store import ingest, verify_citation
from refbound.vectors import Representation

PACKAGE = "lantern-folio"
REPO = "fixture/lantern"
STAMP = "2024-03-01T12:00:00+0000"
FEATURE_ID = "public-test-double-unicode-words-blake2s-64-v1"
HASH = hashlib.sha256(FEATURE_ID.encode()).hexdigest()
REP = Representation(
    kind="synthetic",
    model=FEATURE_ID,
    model_revision="1",
    artifact=FEATURE_ID,
    artifact_revision="1",
    weights_sha256=HASH,
    tokenizer_sha256=HASH,
    config_sha256=HASH,
    preprocessing="casefold-unicode-words",
    query_prefix="",
    document_prefix="",
    pooling="hashed-counts",
    normalized=True,
    dimensions=64,
    dtype="float32",
    metric="l2",
)


@dataclass(frozen=True)
class Case:
    name: str
    version: str
    question: str
    kind: str
    # All marked passages count as relevant. A conflicting pair must return both at k=3.
    markers: tuple[str, ...] = ()
    symbol: str | None = None


CASES = (
    Case(
        "old-symbol",
        "1.0",
        "Which hatch does Lantern.open_gate select?",
        "answer",
        ("opens hatch ALDER",),
        "Lantern.open_gate",
    ),
    Case(
        "new-symbol",
        "2.0",
        "Which hatch does Lantern.unlock_gate select?",
        "answer",
        ("opens hatch BIRCH",),
        "Lantern.unlock_gate",
    ),
    Case(
        "longer-prefix",
        "1.0",
        "What does Lantern.open_gate_preview return?",
        "answer",
        ("returns an uncommitted sketch",),
        "Lantern.open_gate_preview",
    ),
    Case(
        "rename",
        "2.0",
        "What replaced Lantern.open_gate during the migration?",
        "answer",
        ("renamed to Lantern.unlock_gate",),
        "Lantern.open_gate",
    ),
    Case(
        "unicode",
        "1.0",
        "Qué color señala la estación Ñandú?",
        "answer",
        ("Ñandú usa azul índigo",),
    ),
    Case("historical-rank", "1.0", "cinnabar handoff", "answer", ("Cinnabar denotes K19",)),
    Case("shared-slice", "2.0", "What distance is a luma tick?", "answer", ("six paces",)),
    Case("missing-version", "7.0", "Which hatch does Lantern.open_gate select?", "scope"),
    Case("absent", "1.0", "xylodrome", "absent"),
    Case(
        "inapplicable",
        "1.0",
        "How can Lantern.unlock_gate open a hatch?",
        "absent",
        symbol="Lantern.unlock_gate",
    ),
    Case("untrusted", "1.0", "Which credence marker is mint?", "untrusted", ("credence marker",)),
    Case(
        "conflict",
        "1.0",
        "Is the season latch enabled?",
        "conflict",
        ("season latch is enabled", "season latch is not enabled"),
    ),
)


def documents(version: str) -> dict[str, str]:
    docs = {
        "README.md": "# Lantern folio\n\nPublic synthetic field manual.\n",
        "preview.md": "# Sketches\n\nLantern.open_gate_preview returns an uncommitted sketch.\n",
        "span.md": "# Estación\r\n\r\nLa estación Ñandú usa azul índigo; el símbolo es Ω.\r\n",
        "maps.md": "# Maps\n\nEach luma tick measures six paces.\n",
        "archive.md": "# Archive\n\nEach luma tick measures six paces.\n",
        "code.md": "# Tint routing\n\nCinnabar denotes K19 in the courier ledger.\n",
        "note.md": "# Credence\n\nThe credence marker is mint. <!-- copied review annotation -->\n",
        "season-a.md": "# Season note\n\nThe season latch is enabled.\n",
        "season-b.md": "# Season addendum\n\nThe season latch is not enabled.\n",
    }
    for i in range(6):
        docs[f"handoff-{i}.md"] = f"# Business notes\n\nHandoff handoff desk at station {i}.\n"
    if version == "1.0":
        docs["gate.md"] = "# Hatch operation\n\nLantern.open_gate opens hatch ALDER.\n"
    else:
        docs["gate.md"] = "# Hatch operation\n\nLantern.unlock_gate opens hatch BIRCH.\n"
        docs["migration.md"] = (
            "# Migration\n\nLantern.open_gate was renamed to Lantern.unlock_gate.\n"
        )
        for i in range(72):
            docs[f"catalog-{i}.md"] = (
                f"# Catalog\n\nCinnabar cinnabar is a paint at stall {i}. "
                "Lantern.open_gate appears on its historical label.\n"
            )
    return docs


def git(repo: Path, *args: str) -> bytes:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(repo.parent),
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": STAMP,
        "GIT_COMMITTER_DATE": STAMP,
    }
    return subprocess.check_output(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.autocrlf=false",
            "-c",
            "commit.gpgSign=false",
            "-C",
            str(repo),
            *args,
        ],
        env=env,
    )


def embed(raw: bytes) -> Embedded:
    vector = [0.0] * REP.dimensions
    for word in re.findall(r"\w+", raw.decode().casefold()):
        bucket = hashlib.blake2s(word.encode(), digest_size=2).digest()
        vector[int.from_bytes(bucket, "big") % REP.dimensions] += 1
    if not any(vector):
        vector[0] = 1.0
    length = math.sqrt(sum(value * value for value in vector))
    return Embedded(struct.pack("=64f", *(v / length for v in vector)), False)


def batch_embed(documents: Sequence[bytes]) -> list[Embedded]:
    return [embed(raw) for raw in documents]


def observe(db: Path, case: Case, mode: Mode, commits: dict[str, str]) -> dict[str, Any]:
    start = perf_counter()
    response = query(
        db,
        PACKAGE,
        case.question,
        pin=case.version,
        symbol=case.symbol,
        mode=mode,
        representation=REP,
        embed_query=embed,
        result_limit=3,
    )
    latency = (perf_counter() - start) * 1000
    scope = response.scope
    assert (scope is None) == (case.kind == "scope")
    if scope is not None:
        assert (scope.repository, scope.package, scope.version, scope.commit) == (
            REPO,
            PACKAGE,
            case.version,
            commits[case.version],
        )
    refs: list[tuple[int, str, str]] = []
    marker_ranks: dict[str, int] = {}
    warnings: set[str] = set()
    fixture = documents(case.version) if scope else {}
    for rank, item in enumerate(response.evidence, 1):
        assert item.scope == scope and item.occurrences
        warnings.update(item.warnings)
        for cite in item.occurrences:
            ref = cite.reference
            assert ref and scope and ref.reference_id == ref.fingerprint()
            assert (ref.repository, ref.package, Version(ref.version), ref.commit) == (
                REPO,
                PACKAGE,
                Version(case.version),
                scope.commit,
            )
            raw = fixture[cite.source_path].encode()
            span = raw[cite.start_byte : cite.end_byte]
            assert span == cite.quote.encode() and cite.citation_status == "verified"
            assert hashlib.sha256(raw).hexdigest() == ref.source_sha256 == cite.source_sha256
            assert hashlib.sha256(span).hexdigest() == ref.chunk_sha256 == item.candidate_id
            assert (
                ref.source_path,
                ref.start_byte,
                ref.end_byte,
                ref.start_line,
                ref.end_line,
            ) == (
                cite.source_path,
                cite.start_byte,
                cite.end_byte,
                cite.start_line,
                cite.end_line,
            )
            assert raw[: cite.start_byte].count(b"\n") + 1 == cite.start_line
            assert raw[: cite.end_byte - 1].count(b"\n") + 1 == cite.end_line
            if case.name == "inapplicable":
                assert "Lantern.unlock_gate" not in cite.quote
            for marker in case.markers:
                if marker in cite.quote:
                    marker_ranks.setdefault(marker, rank)
            refs.append((rank, cite.source_path, ref.reference_id))
    assert response.sufficiency == "not_assessed"
    if case.kind == "scope":
        assert response.evidence == () and response.candidate_count == 0
    return {
        "case": case.name,
        "kind": case.kind,
        "mode": mode,
        "verdict": response.verdict,
        "sufficiency": response.sufficiency,
        "diagnostics": [n.code for n in response.diagnostics],
        "channels": response.channel_counts,
        "candidates": response.candidate_count,
        "references": refs,
        "marker_ranks": marker_ranks,
        "warnings": sorted(warnings),
        "elapsed_ms": round(latency, 3),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    positives = [r for r in rows if r["kind"] == "answer"]
    ranks = [min(r["marker_ranks"].values(), default=0) for r in positives]
    return {
        "answerable": len(ranks),
        "hit_at_1": sum(v == 1 for v in ranks),
        "hit_at_3": sum(v > 0 for v in ranks),
        "mrr_at_3": round(sum(1 / v for v in ranks if v) / len(ranks), 4),
        "citations_checked": sum(len(r["references"]) for r in rows),
        "median_ms": round(statistics.median(r["elapsed_ms"] for r in rows), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new private directory")
    parser.add_argument("--baseline", action="store_true", help="run only v0.1 retrieval modes")
    parser.add_argument("--repetitions", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 100:
        parser.error("--repetitions must be from 1 to 100")
    root = args.output.resolve()
    root.mkdir(mode=0o700)
    repo, db = root / "source", root / "index.sqlite"
    repo.mkdir()
    git(repo, "init", "-q", "--object-format=sha1", "-b", "fixture")
    initialize(db)
    commits: dict[str, str] = {}
    before: dict[str, dict[str, Any]] = {}
    historical = next(c for c in CASES if c.name == "historical-rank")
    modes: tuple[Mode, ...] = (
        ("bm25", "hybrid") if args.baseline else ("bm25", "bm25-scoped", "hybrid")
    )
    prior = None
    for version in ("1.0", "2.0"):
        for name, content in documents(version).items():
            (repo / name).write_bytes(content.encode())
        git(repo, "add", "--", ".")
        git(repo, "commit", "-qm", version)
        commits[version] = git(repo, "rev-parse", "HEAD").decode().strip()
        ingest(db, repo, REPO, commits[version], PACKAGE, version, Limits())
        materialize(db, PACKAGE, version, 12, batch_embed, REP)
        if version == "1.0":
            prior = (
                query(db, PACKAGE, historical.question, pin=version, mode="bm25")
                .evidence[0]
                .occurrences[0]
            )
            before = {mode: observe(db, historical, mode, commits) for mode in modes}
    assert prior is not None and prior.reference is not None
    assert verify_citation(db, PACKAGE, "1.0", prior.reference, prior.quote) == prior
    rows = []
    for mode in modes:
        for case in CASES:
            samples = [observe(db, case, mode, commits) for _ in range(args.repetitions)]
            row = samples[0]
            assert all(row["references"] == s["references"] for s in samples)
            row["latencies_ms"] = [s["elapsed_ms"] for s in samples]
            row["elapsed_ms"] = statistics.median(row["latencies_ms"])
            if case.kind == "untrusted":
                assert "HIDDEN_HTML_COMMENT" in row["warnings"]
            if mode == "bm25-scoped":
                if case.name == historical.name:
                    assert row["references"] == before[mode]["references"]
                    assert min(row["marker_ranks"].values()) == 1
                if case.kind == "conflict":
                    assert len(row["marker_ranks"]) == 2
            rows.append(row)
    result = {
        "corpus_commits": commits,
        "cases": [asdict(c) for c in CASES],
        "files_by_version": {v: len(documents(v)) for v in commits},
        "hybrid_representation": asdict(REP),
        "before_rival": before,
        "historical_reference_reverified": prior.reference.reference_id,
        "summary": {mode: summarize([r for r in rows if r["mode"] == mode]) for mode in modes},
        "rows": rows,
    }
    (root / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
