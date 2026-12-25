"""Same-input v1.0/candidate benchmark using two shallow HTTPX object stores."""

import argparse
import asyncio
import json
import resource
import statistics
import subprocess
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

from mcp import Client, StdioServerParameters

from refbound.database import initialize
from refbound.inputs import Limits
from refbound.retrieval import query
from refbound.store import ingest

_PINS = (
    ("0.27.2", "609df7ecc0f7cb10a1c998aa9c269bba77337c5f"),
    ("0.28.1", "26d48e0634e6ee9cdc0533996db289ce4b430177"),
)
_QUESTION = "How do I configure request timeouts?"


def times(samples: list[float]) -> dict[str, int | float]:
    p95 = statistics.quantiles(samples, n=20, method="inclusive")[18]
    return {
        "iterations": len(samples),
        "p50_ms": round(statistics.median(samples) * 1000, 3),
        "p95_ms": round(p95 * 1000, 3),
    }


async def mcp_calls(index: Path) -> dict[str, Any]:
    options = StdioServerParameters(
        command=sys.executable, args=["-m", "refbound", "--db", str(index), "mcp"]
    )
    start = perf_counter()
    async with Client(options, read_timeout_seconds=10) as client:
        setup_ms = (perf_counter() - start) * 1000
        samples = []
        for _ in range(30):
            start = perf_counter()
            result = await client.call_tool("list_versions", {"package": "httpx"})
            samples.append(perf_counter() - start)
            assert not result.is_error and len(result.structured_content["versions"]) == 2
        return {"setup_ms": round(setup_ms, 3), "list_versions": times(samples)}


def benchmark(corpus: Path, work: Path) -> dict[str, Any]:
    work.mkdir()
    index = work / "index.sqlite3"
    initialize(index)
    ingestions = []
    for version, commit in _PINS:
        start = perf_counter()
        ingest(
            index, corpus / f"httpx-{version}", "encode/httpx", commit, "httpx", version, Limits()
        )
        ingestions.append(round(perf_counter() - start, 3))
    modes: dict[str, Any] = {}
    for mode in ("bm25", "bm25-scoped"):
        start = perf_counter()
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "refbound",
                "--db",
                str(index),
                "query",
                "httpx",
                _QUESTION,
                "--version",
                "0.28.1",
                "--mode",
                mode,
            ],
            capture_output=True,
            check=True,
            timeout=10,
        )
        cold = perf_counter() - start
        assert json.loads(result.stdout)["scope"]["commit"] == _PINS[1][1]
        timings = []
        for _ in range(80):
            start = perf_counter()
            response = query(index, "httpx", _QUESTION, pin="0.28.1", mode=mode)
            timings.append(perf_counter() - start)
            assert response.evidence
        modes[mode] = {
            "fresh_process_ms": round(cold * 1000, 3),
            **times(timings),
            "citation_ids": [
                item.reference.reference_id
                for hit in response.evidence
                for item in hit.occurrences
                if item.reference is not None
            ],
        }
    return {
        "index_seconds_first_and_incremental": ingestions,
        "index_bytes": index.stat().st_size,
        "modes": modes,
        "mcp": asyncio.run(mcp_calls(index)),
        "peak_main_rss_platform_units": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    print(json.dumps(benchmark(args.corpus, args.work), indent=2))
