"""Materialize v1.1-eval-1 and replay its exposed inputs for development."""

import argparse
import csv
import json
import platform
import resource
import sqlite3
import subprocess
from collections.abc import Iterable
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Any

from evaluation_metrics import (
    DatasetItem,
    SnapshotIdentity,
    SourceSpan,
    check_isolation,
    demo_spans,
)
from evaluation_metrics import rank_metrics as score_anchors

from refbound.answer import ask_index
from refbound.api_compare import compare
from refbound.application import verify_index
from refbound.call_gate import check_calls
from refbound.database import initialize
from refbound.embeddings import REPRESENTATION, ModelSettings, embedding_runtime
from refbound.generator import GeneratorSettings
from refbound.git_source import read_snapshot
from refbound.inputs import Limits, RefboundError
from refbound.materialize import materialize
from refbound.policy import DEFAULT_POLICY, MINILM_ANSWER_POLICY, load_policy, retrieval_fingerprint
from refbound.ranking import RetrievalSettings
from refbound.registry import LIBRARIES, Library, Release
from refbound.reranker import RerankSettings, reranker_fingerprint, reranking_runtime
from refbound.retrieval import Evidence, Mode, TrustRun, query
from refbound.store import ingest

HERE = Path(__file__).resolve().parent
MODEL = ModelSettings()
RANKER = RerankSettings(profile="minilm-v1")
GENERATOR = GeneratorSettings(model="smollm2-1.7b-q4")
RETRIEVAL = RetrievalSettings()
POLICY = DEFAULT_POLICY.with_name("minilm-v1.json")
REPOSITORIES = {library.package: library.repository for library in LIBRARIES}
MODES: tuple[tuple[str, Mode, bool], ...] = (
    ("bm25", "bm25", False),
    ("bm25-scoped", "bm25-scoped", False),
    ("dense", "dense", False),
    ("hybrid-nosymbols", "hybrid", False),
    ("hybrid", "hybrid", True),
    ("reranked", "hybrid", True),
)


def source_repo(corpus: Path, library: Library, release: Release) -> Path:
    slug = library.repository.rsplit("/", 1)[1]
    return corpus / (release.tag if library.package == "langchain" else f"{slug}-{release.tag}")


def rows(name: str) -> list[dict[str, str]]:
    with (HERE / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def anchor(
    corpus: Path, library: Library, release: Release, path: str, lines: str
) -> dict[str, Any]:
    snapshot = read_snapshot(
        source_repo(corpus, library, release),
        release.commit,
        Limits(),
        lambda _: {path},
        skip_links=True,
    )
    (blob,) = snapshot.blobs
    first, _, end = lines.partition("-")
    start_line, end_line = int(first), int(end or first)
    parts = blob.raw.splitlines(keepends=True)
    if not 1 <= start_line <= end_line <= len(parts):
        raise ValueError(f"invalid source selector: {path}:{lines}")
    raw = b"".join(parts[start_line - 1 : end_line])
    quote = raw.strip()
    if not quote:
        raise ValueError(f"empty source selector: {path}:{lines}")
    start = sum(map(len, parts[: start_line - 1])) + len(raw) - len(raw.lstrip())
    return {
        "commit": snapshot.commit,
        "path": path,
        "blob": blob.oid,
        "sha256": sha256(blob.raw).hexdigest(),
        "start_byte": start,
        "end_byte": start + len(quote),
        "lines": lines,
        "quote": quote.decode("utf-8"),
    }


def freeze(corpus: Path) -> dict[str, Any]:
    libraries = {lib.package: lib for lib in LIBRARIES}
    cases: list[dict[str, Any]] = []
    for row in rows("v110-retrieval.tsv"):
        library = libraries[row["package"]]
        for version in (
            [release.version for release in library.releases]
            if row["version"] == "both"
            else [row["version"]]
        ):
            release = next((r for r in library.releases if r.version == version), None)
            if (release is None) != (row["kind"] == "unavailable"):
                raise ValueError(f"invalid registry scope: {library.package} {version}")
            source = None
            if row["path"]:
                assert release is not None
                if not any(
                    row["path"].startswith(prefix)
                    if prefix.endswith("/")
                    else row["path"] == prefix
                    for prefix in release.paths
                ):
                    raise ValueError(f"anchor outside curated source selection: {row['path']}")
                source = anchor(corpus, library, release, row["path"], row["lines"])
            cases.append(
                {
                    **row,
                    "id": f"r{len(cases) + 1:02}",
                    "version": version,
                    "commit": release.commit if release else None,
                    "anchor": source,
                }
            )
    structural = []
    for row in rows("v110-structural.tsv"):
        library = libraries[row["package"]]
        old, new = library.releases
        structural.append(
            {
                **row,
                "old": old.version,
                "new": new.version,
                "old_anchor": anchor(corpus, library, old, row["path"], row["before_lines"]),
                "new_anchor": anchor(corpus, library, new, row["path"], row["after_lines"]),
            }
        )
    return {
        "protocol": "v1.1-eval-1",
        "retrieval": asdict(RETRIEVAL),
        "policy": load_policy(POLICY).fingerprint(),
        "reranker": reranker_fingerprint(RANKER.manifest),
        "embedding": REPRESENTATION.fingerprint(),
        "retrieval_fingerprint": retrieval_fingerprint("hybrid", RETRIEVAL, RANKER, True),
        "model_settings": {"batch_size": MODEL.batch_size, "threads": MODEL.threads},
        "generator": asdict(GENERATOR),
        "cases": cases,
        "structural": structural,
    }


def dump(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def rank_metrics(results: Iterable[Iterable[dict[str, Any]]], case: dict[str, Any]) -> Any:
    """Use canonical package/version and the exact repository, commit and file scope."""
    target = case["anchor"]
    if target is None:
        return None
    if target["commit"] != case["commit"]:
        raise ValueError(f"{case['id']}: anchor and requested snapshot disagree")
    scope = snapshot_identity(case["package"], case["version"], case["commit"])
    return score_anchors(
        results,
        [
            SourceSpan(
                scope, target["path"], target["sha256"], target["start_byte"], target["end_byte"]
            )
        ],
    )


def snapshot_identity(package: str, version: str, commit: str) -> SnapshotIdentity:
    return SnapshotIdentity(package, version, REPOSITORIES[package], commit)


def dataset_items(manifest: dict[str, Any]) -> Iterable[DatasetItem]:
    for case in manifest["cases"]:
        anchor = case.get("anchor")
        spans: tuple[SourceSpan, ...] = ()
        if anchor is not None:
            if anchor["commit"] != case["commit"]:
                raise ValueError(f"{case['id']}: anchor and requested snapshot disagree")
            repository = case.get("repository") or REPOSITORIES[case["package"]]
            spans = (
                SourceSpan(
                    SnapshotIdentity(case["package"], case["version"], repository, case["commit"]),
                    anchor["path"],
                    anchor["sha256"],
                    anchor["start_byte"],
                    anchor["end_byte"],
                ),
            )
        yield DatasetItem(
            case["id"], case["package"], case["group"], case["question"], spans, case["version"]
        )


def audit_isolation(manifest: dict[str, Any], exposures: Iterable[Path]) -> None:
    site = HERE.parent / "site"
    browser = json.loads((site / "corpus.json").read_text(encoding="utf-8"))
    recordings = json.loads((site / "recordings.json").read_text(encoding="utf-8"))
    recorded_queries = (
        DatasetItem(f"demo-{i}", "httpx", f"demo-{i}", question)
        for i, question in enumerate(recordings["questions"], 1)
    )
    exposed = [
        item
        for path in exposures
        for item in dataset_items(json.loads(path.read_text(encoding="utf-8")))
    ]
    check_isolation(dataset_items(manifest), [*recorded_queries, *exposed], demo_spans(browser))


def replay(
    db: Path, sources: Iterable[Any], package: str, version: str, commit: str | None
) -> dict[str, int]:
    total = wrong_scope = failures = 0
    expected = snapshot_identity(package, version, commit) if commit is not None else None
    for source in sources:
        total += 1
        ref = source.reference
        if ref is None:
            failures += 1
            continue
        wrong_scope += expected is None or not expected.matches(asdict(ref))
        try:
            failures += (
                verify_index(db, package, version, ref, source.quote)["citation_status"]
                != "verified"
            )
        except (RefboundError, sqlite3.Error, OSError):
            failures += 1
    return {"citations": total, "wrong_scope": wrong_scope, "failed_replay": failures}


def score_ranking(
    db: Path, case: dict[str, Any], evidence: tuple[Evidence, ...], *, selected: bool
) -> dict[str, Any]:
    groups = [item.occurrences[:1] if selected else item.occurrences for item in evidence]
    return {
        "rank": rank_metrics(
            ([asdict(s.reference) for s in group if s.reference is not None] for group in groups),
            case,
        ),
        **replay(
            db,
            (s for group in groups for s in group),
            case["package"],
            case["version"],
            case["commit"],
        ),
    }


def scope_ok(scope: Any, case: dict[str, Any]) -> bool:
    if case["commit"] is None:
        return scope is None
    return scope is not None and snapshot_identity(
        case["package"], case["version"], case["commit"]
    ).matches(asdict(scope))


def expected_changes(case: dict[str, Any]) -> list[tuple[str, str]]:
    """A rename can have both an addition and a removal. Require the exact set."""
    primary = [case["label"], case["impact"]]
    pairs = case.get("expected_changes", [primary])
    if (
        not isinstance(pairs, list)
        or not pairs
        or pairs[0] != primary
        or any(
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(value, str) and value.strip() for value in pair)
            for pair in pairs
        )
    ):
        raise ValueError("invalid expected structural changes")
    changes = sorted({(label, impact) for label, impact in pairs})
    if len(changes) != len(pairs):
        raise ValueError("duplicate expected structural changes")
    return changes


def structural(db: Path, case: dict[str, Any]) -> dict[str, Any]:
    package, symbol = case["package"], case["symbol"]
    old, new = case["old"], case["new"]
    compared = compare(db, package, old, new, symbol)
    changes = sorted({(change.label, change.impact) for change in compared.changes})
    source = f"import {package}\n{case['call']}\n".encode()
    called = check_calls(db, package, old, new, package, source)
    findings = [
        (item.call.symbol, item.call.line, item.before, item.after, item.verdict)
        for item in called.findings
    ]
    before, after = case["before"], case["after"]
    verdict = {
        ("binds", "binds"): "binds-both",
        ("binds", "rejects"): "breaking",
        ("rejects", "rejects"): "baseline-rejects",
        ("unknown", "unknown"): "unknown",
    }[before, after]
    citations = []
    pairs = [(compared.before, compared.after)] + [
        (pair.before, pair.after) for pair in called.declarations
    ]
    for left, right in pairs:
        for endpoint, version, key in ((left, old, "old_anchor"), (right, new, "new_anchor")):
            citations.append(replay(db, endpoint.evidence, package, version, case[key]["commit"]))
    return {
        "kind": "structural",
        "symbol": symbol,
        "changes": changes,
        "findings": findings,
        "changes_correct": changes == expected_changes(case),
        "call_correct": findings == [(symbol, 2, before, after, verdict)],
        "endpoint_status": [compared.before.status, compared.after.status],
        "scope_ok": all(
            scope_ok(
                endpoint.scope,
                {"package": package, "version": version, "commit": case[key]["commit"]},
            )
            for endpoint, version, key in (
                (compared.before, old, "old_anchor"),
                (compared.after, new, "new_anchor"),
            )
        ),
        "replay": citations,
    }


def run(
    manifest: dict[str, Any],
    work: Path,
    index_dir: Path,
    policy: Path,
    *,
    answers_only: bool = False,
) -> None:
    work.mkdir(parents=True, exist_ok=True)
    with (
        (work / "predictions.jsonl").open("x", encoding="utf-8") as log,
        embedding_runtime(MODEL) as embedder,
        reranking_runtime(MODEL.root, RANKER) as ranker,
    ):

        def emit(record: dict[str, Any]) -> None:
            print(dump(record), file=log, flush=True)

        emit(
            {
                "kind": "environment",
                "split": "development",
                "scorer": "canonical-scope-v1",
                "policy": load_policy(policy).fingerprint(),
                "implementation": subprocess.check_output(
                    ["git", "-C", HERE, "rev-parse", "HEAD"], text=True, timeout=10
                ).strip(),
                "platform": platform.platform(),
                "sqlite": sqlite3.sqlite_version,
            }
        )
        for lib in LIBRARIES:
            db = index_dir / f"{lib.package}.sqlite3"
            if not db.is_file():
                raise ValueError(f"missing curated snapshot index: {lib.package}")
            for release in () if answers_only else lib.releases:
                start = monotonic()
                try:
                    vectors = materialize(
                        db, lib.package, release.version, MODEL.batch_size, embedder.embed
                    )
                    emit(
                        {
                            "kind": "vectors",
                            "package": lib.package,
                            "version": release.version,
                            "seconds": monotonic() - start,
                            "details": asdict(vectors),
                            "db_bytes": db.stat().st_size,
                        }
                    )
                except (RefboundError, OSError, sqlite3.Error) as error:
                    emit(
                        {
                            "kind": "vector_error",
                            "package": lib.package,
                            "version": release.version,
                            "error": str(error),
                        }
                    )
            cases = (row for row in manifest["cases"] if row["package"] == lib.package)
            for case in cases:
                for variant, mode, symbols in () if answers_only else MODES:
                    trust = (
                        TrustRun(ranker.score, RANKER, policy, True)
                        if variant == "reranked"
                        else None
                    )
                    start = monotonic()
                    result = query(
                        db,
                        lib.package,
                        case["question"],
                        pin=case["version"],
                        mode=mode,
                        include_symbols=symbols,
                        trust=trust,
                        embed_query=lambda raw: embedder.embed([raw], query=True)[0],
                    )
                    elapsed = monotonic() - start
                    source = result.diagnostic_candidates if trust else result.evidence
                    common = {
                        "id": case["id"],
                        "seconds": elapsed,
                        "verdict": result.verdict,
                        "scope_ok": scope_ok(result.scope, case),
                        "diagnostics": [asdict(d) for d in result.diagnostics],
                    }
                    emit(
                        {
                            **common,
                            "kind": variant,
                            "references": [
                                [asdict(c.reference) for c in item.occurrences if c.reference]
                                for item in source
                            ],
                            **score_ranking(db, case, source, selected=bool(trust)),
                        }
                    )
                    if trust:
                        emit(
                            {
                                **common,
                                "kind": "accepted",
                                **score_ranking(db, case, result.evidence, selected=True),
                                "evidence": [
                                    [asdict(s) for s in item.occurrences]
                                    for item in result.evidence
                                ],
                                "signals": asdict(result.decision_signals)
                                if result.decision_signals
                                else None,
                            }
                        )
                start = monotonic()
                answer = ask_index(
                    db,
                    lib.package,
                    case["question"],
                    case["version"],
                    MODEL,
                    RETRIEVAL,
                    RANKER,
                    policy,
                    GENERATOR,
                )
                elapsed = monotonic() - start
                emit(
                    {
                        "kind": "answer",
                        "id": case["id"],
                        "seconds": elapsed,
                        "scope_ok": scope_ok(answer.scope, case),
                        "answer": asdict(answer),
                        **replay(
                            db,
                            answer.citations.values(),
                            lib.package,
                            case["version"],
                            case["commit"],
                        ),
                    }
                )
            for task in () if answers_only else manifest["structural"]:
                if task["package"] == lib.package:
                    try:
                        emit(structural(db, task))
                    except (RefboundError, OSError, sqlite3.Error) as error:
                        emit(
                            {
                                "kind": "structural_error",
                                "symbol": task["symbol"],
                                "error": str(error),
                            }
                        )
        emit({"kind": "parent_maxrss", "value": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss})


def baseline(manifest: dict[str, Any], corpus: Path, work: Path, old_cli: Path) -> None:
    """Use identical full Markdown ingestion for both binaries, separate from registry scoring."""
    work.mkdir(parents=True, exist_ok=True)
    lib = next(item for item in LIBRARIES if item.package == "httpx")
    old = work / "old.sqlite"
    new = work / "new.sqlite"

    def cli(database: Path, *args: str) -> Any:
        return json.loads(subprocess.check_output([old_cli, "--db", database, *args], timeout=60))

    cli(old, "init")
    initialize(new)
    for release in lib.releases:
        repo = source_repo(corpus, lib, release)
        cli(
            old,
            "ingest",
            "--repo",
            str(repo),
            "--repository",
            lib.repository,
            "--ref",
            release.commit,
            "--package",
            lib.package,
            "--version",
            release.version,
        )
        ingest(new, repo, lib.repository, release.commit, lib.package, release.version, Limits())
    for case in manifest["cases"]:
        if case["package"] != lib.package:
            continue
        for mode in ("bm25", "bm25-scoped"):
            left = cli(
                old,
                "query",
                lib.package,
                case["question"],
                "--version",
                case["version"],
                "--mode",
                mode,
            )
            right = query(new, lib.package, case["question"], pin=case["version"], mode=mode)
            refs = [[s["reference"] for s in item["occurrences"]] for item in left["evidence"]]
            newrefs = [
                [asdict(s.reference) for s in item.occurrences if s.reference]
                for item in right.evidence
            ]
            print(
                dump(
                    {
                        "id": case["id"],
                        "mode": mode,
                        "old": rank_metrics(refs, case),
                        "new": rank_metrics(newrefs, case),
                        "same_citations": refs == newrefs,
                        "verdicts": [left["verdict"], right.verdict],
                    }
                )
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--expect", help="Expected SHA-256 of the materialized source manifest")
    parser.add_argument("--manifest", type=Path, help="Reuse a previously materialized manifest")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--indexes", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument(
        "--development", action="store_true", help="Run exposed cases as development"
    )
    parser.add_argument(
        "--previous-policy", action="store_true", help="Use historical evidence policy"
    )
    parser.add_argument(
        "--answers-only", action="store_true", help="Replay answers against prepared vector indexes"
    )
    parser.add_argument("--check-isolation", action="store_true", help="Preflight; do not infer")
    parser.add_argument(
        "--exposed-manifest",
        type=Path,
        action="append",
        default=[],
        help="Prior normalized evaluation or development manifest; repeat for each exposure set",
    )
    args = parser.parse_args()
    if args.manifest is None:
        manifest = freeze(args.corpus)
        text = dump(manifest) + "\n"
    else:
        text = args.manifest.read_text(encoding="utf-8")
        manifest = json.loads(text)
    if args.check_isolation:
        if args.work is not None:
            parser.error("--check-isolation does not run inference")
        try:
            audit_isolation(manifest, args.exposed_manifest)
        except ValueError as error:
            parser.error(str(error))
        print("No automatic isolation conflicts; related topic groups still require source review.")
        return
    if args.work is None:
        print(text, end="")
        return
    if args.expect != sha256(text.encode("utf-8")).hexdigest():
        parser.error("evaluation requires the pre-inference manifest digest")
    if not args.development:
        parser.error("v1.1-eval-1 is exposed; use --development with a new output directory")
    if args.baseline is not None:
        baseline(manifest, args.corpus, args.work, args.baseline)
    elif args.indexes is not None:
        run(
            manifest,
            args.work,
            args.indexes,
            POLICY if args.previous_policy else MINILM_ANSWER_POLICY,
            answers_only=args.answers_only,
        )
    else:
        parser.error("provide curated --indexes or a v1.0.0 --baseline binary")


if __name__ == "__main__":
    main()
