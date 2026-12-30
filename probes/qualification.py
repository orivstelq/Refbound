"""Record sealed v1.1 predictions before any semantic adjudication."""

import argparse
import json
import platform
import resource
import sqlite3
import subprocess
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from v110_eval import (
    GENERATOR,
    MODEL,
    MODES,
    RANKER,
    RETRIEVAL,
    anchor,
    audit_isolation,
    dump,
    expected_changes,
    structural,
)

from refbound.answer import answer_from_query
from refbound.embeddings import REPRESENTATION, embedding_runtime
from refbound.policy import MINILM_ANSWER_POLICY, load_policy
from refbound.registry import CATALOGUE, get_release
from refbound.reranker import reranker_fingerprint, reranking_runtime
from refbound.retrieval import TrustRun, query


def validate(manifest: dict[str, Any], corpus: Path, development: Path) -> None:
    audit_isolation(manifest, [development])
    expected = {(lib.package, r.version) for lib in CATALOGUE for r in lib.releases}
    found = set()
    for case in manifest["cases"]:
        pair = case["package"], case["version"]
        if case["kind"] == "unavailable":
            if case["commit"] or case["anchor"]:
                raise ValueError("unexpected unavailable evidence")
            if pair in expected:
                raise ValueError("control resolves")
            continue
        lib, rel = get_release(*pair)
        found.add(pair)
        if rel.commit != case["commit"]:
            raise ValueError("wrong source scope")
        ref = case["anchor"]
        if case["kind"] == "none":
            if ref:
                raise ValueError("unexpected unsupported evidence")
        elif ref != anchor(corpus, lib, rel, ref["path"], ref["lines"]):
            raise ValueError("source anchor differs from immutable bytes")
    if found != expected:
        raise ValueError("missing registry coverage")
    for task in manifest["structural"]:
        expected_changes(task)
        for side in ("old", "new"):
            lib, rel = get_release(task["package"], task[side])
            ref = task[side + "_anchor"]
            if ref != anchor(corpus, lib, rel, ref["path"], ref["lines"]):
                raise ValueError("declaration anchor differs from immutable bytes")


def run(manifest: dict[str, Any], output: Path, indexes: Path, extra: Path) -> None:
    def database(package: str) -> Path:
        name = package + ".sqlite3"
        return (extra if (extra / name).is_file() else indexes) / name

    policy = load_policy(MINILM_ANSWER_POLICY)
    with (
        output.open("x", encoding="utf-8") as stream,
        embedding_runtime(MODEL) as embedder,
        reranking_runtime(MODEL.root, RANKER) as ranker,
    ):

        def emit(data: object) -> None:
            print(dump(data), file=stream, flush=True)

        emit(
            {
                "kind": "environment",
                "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "platform": platform.platform(),
                "sqlite": sqlite3.sqlite_version,
                "policy": policy.fingerprint(),
                "embedding": REPRESENTATION.fingerprint(),
                "reranker": reranker_fingerprint(RANKER.manifest),
                "settings": [asdict(x) for x in (RETRIEVAL, RANKER, GENERATOR)],
            }
        )
        for task in manifest["structural"]:
            emit(structural(database(task["package"]), task))
        for case in manifest["cases"]:
            package = case["package"]
            db = database(package)
            for variant, mode, symbols in MODES:
                start = monotonic()
                trust = (
                    TrustRun(ranker.score, RANKER, MINILM_ANSWER_POLICY, True)
                    if variant == "reranked"
                    else None
                )
                result = query(
                    db,
                    package,
                    case["question"],
                    pin=case["version"],
                    mode=mode,
                    include_symbols=symbols,
                    trust=trust,
                    embed_query=lambda raw: embedder.embed([raw], query=True)[0],
                )
                elapsed = monotonic() - start
                emit(
                    {
                        "id": case["id"],
                        "kind": variant,
                        "seconds": elapsed,
                        "result": asdict(result),
                    }
                )
                if trust:
                    answer = answer_from_query(db, case["question"], result, MODEL.root, GENERATOR)
                    emit(
                        {
                            "id": case["id"],
                            "kind": "answer",
                            "seconds": monotonic() - start,
                            "answer": asdict(answer),
                        }
                    )
        emit({"kind": "rss", "bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss})


def context(manifest: dict[str, Any], output: Path) -> None:
    libs = {lib.package: lib for lib in CATALOGUE}
    with output.open("x", encoding="utf-8") as stream:
        for row in manifest["cases"]:
            if row["id"] not in manifest["comparative_ids"]:
                continue
            lib = libs[row["package"]]
            tag = (
                get_release(lib.package, row["version"])[1].tag
                if row["commit"]
                else ("v" if lib.releases[0].tag.startswith("v") else "") + row["version"]
            )
            library = f"/{lib.repository}@{tag}"
            params = urlencode(dict(libraryId=library, query=row["question"], type="json"))
            start = monotonic()
            retry = None
            status = None
            try:
                with urlopen(
                    "https://context7.com/api/v2/context?" + params, timeout=30
                ) as response:
                    status = response.status
                    retry = response.headers.get("Retry-After")
                    raw = response.read(1024 * 1024 + 1)
                    if len(raw) > 1024 * 1024:
                        raise ValueError("oversize response")
                    data = json.loads(raw)
            except HTTPError as error:
                status, retry = error.code, error.headers.get("Retry-After")
                data = {"error": error.code}
            except (ValueError, OSError) as exc:
                data = {"error": type(exc).__name__}
            print(
                dump(
                    {
                        "id": row["id"],
                        "requested": library,
                        "response": data,
                        "seconds": monotonic() - start,
                        "status": status,
                        "retry": retry,
                    }
                ),
                file=stream,
                flush=True,
            )
            if retry or status == 429:
                raise RuntimeError("service rate limit, see recorded response")
            sleep(0.7)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("validate", "product", "context"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("expected")
    parser.add_argument("output", type=Path)
    parser.add_argument("indexes", type=Path)
    parser.add_argument("extra", type=Path)
    args = parser.parse_args()
    content = args.manifest.read_bytes()
    if sha256(content).hexdigest() != args.expected:
        parser.error("manifest digest mismatch")
    cases = json.loads(content)
    if args.mode == "validate":
        validate(cases, args.indexes, args.extra)
    elif args.mode == "product":
        run(cases, args.output, args.indexes, args.extra)
    else:
        context(cases, args.output)
