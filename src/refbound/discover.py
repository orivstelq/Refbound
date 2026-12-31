"""Product search uses only unassessed, pinned evidence."""

from contextlib import ExitStack
from dataclasses import asdict
from hashlib import sha256
from typing import Any

from refbound.api_compare import declaration
from refbound.database import connection
from refbound.embeddings import Embedded, ModelSettings, embedding_runtime
from refbound.inputs import InputError, RefboundError
from refbound.reranker import RerankSettings, reranking_runtime
from refbound.retrieval import Mode, QueryResult, TrustRun, query
from refbound.store import Citation, verify_citation
from refbound.workspace import database, home, require, selected


def inspect_api(symbol: str, pin: str | None, parameter: str | None) -> dict[str, Any]:
    """Report only declared facts, keeping missing names distinct from rejected calls."""
    if parameter is not None and (len(parameter) > 512 or not parameter.isidentifier()):
        raise InputError("use a single Python parameter name")
    binding = require(selected() if pin is None else pin)
    side = declaration(database(), binding, symbol)
    status = side.status
    found = None
    if status == "PRESENT":
        if not side.evidence or side.symbol is None:
            raise RefboundError("missing declaration evidence. Check refbound doctor --workspace")
        if parameter is not None:
            params = side.symbol.parameters
            if params is None:
                status = "SIGNATURE_UNKNOWN"
            else:
                found = next((p for p in params if p.name == parameter), None)
                status = "DECLARED" if found else "NOT_DECLARED"
    return {
        "status": status,
        "symbol": symbol,
        "parameter": parameter,
        "declaration": asdict(found) if found else None,
        "endpoint": asdict(side),
        "basis": "static inventory only",
    }


def search(
    question: str,
    pin: str | None = None,
    mode: Mode | None = None,
    limit: int = 4,
    rerank: bool = False,
    *,
    focused: bool = False,
) -> QueryResult:
    binding = require(selected() if pin is None else pin)
    if focused:
        if rerank or mode not in (None, "hybrid") or limit > 10:
            raise InputError("use --focused alone with hybrid and a limit of at most 10")
        rerank = True
    if rerank and mode not in (None, "hybrid"):
        raise InputError("use --rerank with hybrid")
    if mode is None:
        with connection(database(), vectors=False) as db:
            vectors = db.execute(
                "SELECT 1 FROM vector_coverage WHERE snapshot_id=?", (binding.snapshot_id,)
            ).fetchone()
        mode = "hybrid" if vectors or rerank else "bm25"
    with ExitStack() as stack:
        trust = None
        model = ModelSettings(home() / "models")
        if rerank:
            settings = RerankSettings(profile="minilm-v1")
            ranker = stack.enter_context(reranking_runtime(model.root, settings))
            trust = TrustRun(ranker.score, settings, focused=focused)
        embed = None
        if mode in ("hybrid", "dense"):
            runtime = stack.enter_context(embedding_runtime(model))

            def encode(raw: bytes) -> Embedded:
                return runtime.embed([raw], query=True)[0]

            embed = encode
        result = query(
            database(),
            binding.package,
            question,
            pin=binding.version,
            mode=mode,
            result_limit=limit,
            embed_query=embed,
            trust=trust,
        )
    if result.verdict == "RETRIEVAL_UNAVAILABLE":
        raise RefboundError(
            "retrieval unavailable. Check refbound doctor and vector coverage or try --mode bm25"
        )
    if result.scope != binding or result.sufficiency != "not_assessed":
        raise RefboundError(f"snapshot mismatch or unavailable query ({result.verdict})")
    return result


def replay(result: QueryResult, n: int) -> Citation:
    if not 1 <= n <= len(result.evidence):
        raise InputError("choose a displayed rank")
    citation = result.evidence[n - 1].occurrences[0]
    ref = citation.reference
    if ref is None:
        raise RefboundError("missing citation")
    return verify_citation(database(), ref.package, ref.version, ref, citation.quote)


def details(result: QueryResult, n: int) -> dict[str, Any]:
    quote = replay(result, n)
    ref = quote.reference
    assert ref is not None
    with connection(database(), vectors=False) as db:
        row = db.execute(
            "SELECT original FROM source_files WHERE snapshot_id=? AND path=?",
            (result.evidence[n - 1].scope.snapshot_id, quote.source_path),
        ).fetchone()
    if not row or sha256(row[0]).hexdigest() != ref.source_sha256:
        raise RefboundError("source changed during replay")
    lines = row[0].decode("utf-8").split("\n")
    return {
        "citation": asdict(quote),
        "before": "\n".join(lines[max(0, ref.start_line - 4) : ref.start_line - 1])[-500:],
        "after": "\n".join(lines[ref.end_line : ref.end_line + 6])[:900],
        "url": f"https://github.com/{ref.repository}/blob/{ref.commit}/{ref.source_path}#L{ref.start_line}-L{ref.end_line}",
    }
