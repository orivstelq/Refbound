"""Trace retrieval and replay verified oracle evidence on the exposed v1.1 set."""

import argparse
import json
import resource
from dataclasses import asdict, is_dataclass, replace
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Any

from v110_eval import GENERATOR, MODEL, RANKER, RETRIEVAL, rank_metrics, replay, scope_ok

from refbound.answer import answer_from_query
from refbound.database import connection, transaction
from refbound.embeddings import embedding_runtime
from refbound.policy import MINILM_ANSWER_POLICY, load_policy
from refbound.ranking import Component
from refbound.reranker import reranking_runtime
from refbound.retrieval import Evidence, TrustRun, _rerank, _trust_result, query
from refbound.signals import facets, reranker_input, warnings
from refbound.store import Binding, citations

EXPOSED = "d08e4a6090684baf28240d42b5b88e84c1ceee598b08a2ad104cf2318832873d"


def encode(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def inspect_index(
    db_path: Path, scope: Binding | None, case: dict[str, Any]
) -> tuple[dict[str, Any], tuple[Evidence, ...]]:
    anchor = case["anchor"]
    if anchor is None or not scope_ok(scope, case):
        return {}, ()
    assert scope is not None
    with connection(db_path, vectors=False) as db, transaction(db):
        file = db.execute(
            "SELECT id, original, sha256, blob_oid FROM source_files "
            "WHERE snapshot_id = ? AND path = ?",
            (scope.snapshot_id, anchor["path"]),
        ).fetchone()
        if file is None:
            return {"file_indexed": False}, ()
        file_id, raw, digest, blob = file
        start, end = anchor["start_byte"], anchor["end_byte"]
        exact = (
            sha256(raw).hexdigest() == digest == anchor["sha256"]
            and blob == anchor["blob"]
            and raw[start:end] == anchor["quote"].encode("utf-8")
        )
        nearby = db.execute(
            "SELECT id, chunk_sha256, start_byte, end_byte, start_line, end_line "
            "FROM occurrences WHERE snapshot_id = ? AND file_id = ? "
            "AND end_byte > ? AND start_byte < ? ORDER BY start_byte, end_byte",
            (scope.snapshot_id, file_id, start, end),
        ).fetchall()
        oracle = []
        for occurrence_id, chunk, left, right, _, _ in nearby:
            if exact and left <= start and right >= end:
                count, sources = citations(db, scope, chunk, 1, occurrence_id, verify_headings=True)
                # Simulate an occurrence retrieved by both channels. Give the
                # normal policy its reranker score, source and lexical signals.
                channels = {"bm25": Component(1, 0.0), "dense": Component(1, 0.0)}
                oracle.append(
                    Evidence(
                        chunk,
                        scope,
                        channels,
                        0.0,
                        count,
                        sources,
                        warnings=warnings(reranker_input(sources[0])),
                    )
                )
        return {
            "file_indexed": True,
            "anchor_bytes_match": exact,
            "overlapping_occurrences": nearby,
        }, tuple(oracle)


def first_rank(ids: list[str], gold: set[str]) -> int | None:
    return next((rank for rank, key in enumerate(ids, 1) if key in gold), None)


def run(manifest: dict[str, Any], indexes: Path, output: Path) -> None:
    policy = load_policy(MINILM_ANSWER_POLICY)
    with (
        output.open("x", encoding="utf-8") as stream,
        embedding_runtime(MODEL) as embedder,
        reranking_runtime(MODEL.root, RANKER) as ranker,
    ):
        for case in manifest["cases"]:
            db = indexes / f"{case['package']}.sqlite3"
            if not db.is_file():
                raise ValueError(f"missing prepared index for {case['package']}")
            question = case["question"]
            stages: dict[str, Any] = {}
            trust = TrustRun(ranker.score, RANKER, calibration=policy, trace=stages.__setitem__)
            started = monotonic()
            result = query(
                db,
                case["package"],
                question,
                pin=case["version"],
                settings=RETRIEVAL,
                embed_query=lambda raw: embedder.embed([raw], query=True)[0],
                trust=trust,
            )
            retrieved = monotonic()
            answer = answer_from_query(
                db, question, result, MODEL.root, GENERATOR, trace=stages.__setitem__
            )
            finished = monotonic()
            pool = stages.get("reranking", {}).get("candidates", ())
            indexed, gold = inspect_index(db, result.scope, case)
            gold_ids = {item.candidate_id for item in gold}
            rankings = stages.get("retrieval", {})
            ranks = {
                name: first_rank([m.chunk for m in matches], gold_ids)
                for name, matches in rankings.get("channels", {}).items()
            }
            ranks["fused"] = first_rank([m.chunk for m in rankings.get("fused", ())], gold_ids)
            # The reranker and the policy select a concrete occurrence. A
            # duplicate chunk under a different path need not support the rubric.
            for name, evidence in (("reranked", pool), ("accepted", result.evidence)):
                metric = rank_metrics(
                    (
                        [asdict(c.reference) for c in item.occurrences[:1] if c.reference]
                        for item in evidence
                    ),
                    case,
                )
                indexed[f"{name}_metrics"] = metric
                ranks[name] = next(
                    (
                        i
                        for i, item in enumerate(evidence, 1)
                        if any(
                            item.occurrences[0].reference == g.occurrences[0].reference
                            for g in gold
                        )
                    ),
                    None,
                )

            oracle_stages: dict[str, Any] = {}
            oracle_policy = oracle_answer = None
            if gold:
                # Hold out other retrieved passages. Prefer the smallest
                # verified containing occurrence rather than extracting the
                # rubric's anchor as if it were an indexed citation.
                best = min(gold, key=lambda item: len(item.occurrences[0].quote))
                baseline = replace(result, evidence=(best,), diagnostics=())
                (ranked,), (score,) = _rerank(question, (best,), trust)
                oracle_trust = replace(
                    trust,
                    score=lambda _question, _passages: [score],
                    trace=oracle_stages.__setitem__,
                )
                oracle_policy = _trust_result(
                    baseline, question, None, RETRIEVAL, True, RETRIEVAL.result_limit, oracle_trust
                )
                signals = oracle_policy.decision_signals
                assert signals is not None
                supported = facets(question)
                # In the exposed set every partial case asks its unsupported
                # second question after the facet with the gold anchor.
                covered = supported[:1] if case["kind"] == "partial" else supported
                forced = replace(
                    oracle_policy,
                    verdict="SUFFICIENT_EVIDENCE" if covered == supported else "PARTIAL_EVIDENCE",
                    evidence=(ranked,),
                    decision_signals=replace(
                        signals,
                        supported_facets=covered,
                        missing_requirements=supported[len(covered) :],
                    ),
                )
                oracle_answer = answer_from_query(
                    db, question, forced, MODEL.root, GENERATOR, trace=oracle_stages.__setitem__
                )
            print(
                json.dumps(
                    {
                        "case": case["id"],
                        "kind": case["kind"],
                        "indexed": indexed,
                        "gold": gold,
                        "first_ranks": ranks,
                        "result": result,
                        "answer": answer,
                        "scope_ok": scope_ok(answer.scope, case),
                        "replay": replay(
                            db,
                            answer.citations.values(),
                            case["package"],
                            case["version"],
                            case["commit"],
                        ),
                        "seconds": {
                            "retrieval": retrieved - started,
                            "answer": finished - retrieved,
                        },
                        "stages": stages,
                        "oracle_policy": oracle_policy,
                        "oracle_answer": oracle_answer,
                        "oracle_stages": oracle_stages,
                    },
                    default=encode,
                    sort_keys=True,
                    ensure_ascii=False,
                ),
                file=stream,
                flush=True,
            )
        print(
            json.dumps({"parent_maxrss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}),
            file=stream,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("indexes", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = args.manifest.read_bytes()
    if sha256(raw).hexdigest() != EXPOSED:
        parser.error("only the exposed v1.1-eval-1 development manifest is supported")
    run(json.loads(raw), args.indexes, args.output)


if __name__ == "__main__":
    main()
