"""Offline stdio demonstration and timing probe using the official SDK client."""

import argparse
import asyncio
import json
import resource
import statistics
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256
from math import ceil
from pathlib import Path
from time import perf_counter
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult

_HTTPX_QUESTION = "How can I disable a timeout for one request?"
_UNANSWERABLE = "Can I omit gravitational orbital mechanics?"
_VERSIONS = ("0.27.2", "0.28.1")


def _child(args: list[str]) -> None:
    """Record real model loads and max RSS in the child's stderr."""
    import os

    from refbound.cli import main
    from refbound.embeddings import Embedder
    from refbound.reranker import Reranker

    for cls in (Embedder, Reranker):
        original = getattr(cls, "_load")

        def measured(self: Embedder | Reranker, load: Any = original) -> Any:
            print(json.dumps({"loaded": type(self).__name__}), file=sys.stderr, flush=True)
            return load(self)

        setattr(cls, "_load", measured)
    print(json.dumps({"pid": os.getpid()}), file=sys.stderr, flush=True)
    try:
        raise SystemExit(main(args))
    finally:
        print(
            json.dumps({"maxrss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}),
            file=sys.stderr,
            flush=True,
        )


def _stats(values: list[float]) -> dict[str, float]:
    return {"p50": statistics.median(values), "p95": sorted(values)[ceil(0.95 * len(values)) - 1]}


def _rss(pid: int) -> int:
    result = subprocess.run(
        ["/bin/ps", "-o", "rss=", "-p", str(pid)], capture_output=True, timeout=4, check=True
    )
    return int(result.stdout.strip())


def _cli(database: Path, model_root: Path, *command: str) -> tuple[dict[str, Any], float]:
    start = perf_counter()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "refbound",
            "--db",
            str(database),
            "--model-root",
            str(model_root),
            *command,
        ],
        capture_output=True,
        timeout=45,
        check=True,
    )
    payload: dict[str, Any] = json.loads(result.stdout)
    return payload, (perf_counter() - start) * 1000


def _fixture(work: Path) -> Path:
    """Create original documentation and API declarations in a throwaway Git repository."""
    from refbound.api_store import build_api
    from refbound.database import initialize
    from refbound.inputs import Limits
    from refbound.store import ingest

    repo = work / "source"
    repo.mkdir()

    def git(*args: str) -> str:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                *args,
            ],
            capture_output=True,
            timeout=10,
            check=True,
            env={
                "PATH": "/usr/bin:/bin",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
            },
        )
        return result.stdout.decode().strip()

    git("init", "-q", "--initial-branch=main")
    database = work / "example.sqlite"
    initialize(database)
    for pin, declaration, paragraph in (
        ("1", "old_mode=None", "Use old_mode to configure the prism lamp."),
        ("2", "*, glow=False", "Set glow to enable the prism lamp."),
    ):
        (repo / "prism.py").write_text(f"def switch({declaration}):\n    pass\n")
        (repo / "guide.md").write_text(f"# Prism lamp\n\n{paragraph}\n")
        git("add", ".")
        git("commit", "-qm", pin)
        ingest(database, repo, "example/prism", git("rev-parse", "HEAD"), "prism", pin, Limits())
        build_api(database, "prism", pin, repo, "prism")
    return database


async def measure(
    work: Path, database: Path, models: Path, actual: bool, rounds: int | None = None
) -> dict[str, Any]:
    before = sha256(database.read_bytes()).digest()
    package, old, new, symbol = (
        ("httpx", *_VERSIONS, "httpx.Client")
        if actual
        else (
            "prism",
            "1",
            "2",
            "prism.switch",
        )
    )
    scope = {"package": package, "version": new}
    compare_args = {"package": package, "from_version": old, "to_version": new, "symbol": symbol}
    samples: dict[str, list[float]] = {}
    serialization: list[float] = []
    rss = []
    calls = 0
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            str(Path(__file__).resolve()),
            "_child",
            "--db",
            str(database),
            "--model-root",
            str(models),
            "mcp",
        ],
    )

    with (work / "server.stderr").open("w+") as log:
        start = perf_counter()
        async with stdio_client(parameters, errlog=log) as streams:
            spawned = perf_counter()
            async with Client(_borrow(streams), read_timeout_seconds=40) as client:
                connected = perf_counter()
                protocol = client.protocol_version
                assert client.server_info is not None and client.server_info.name == "refbound"
                tools = (await client.list_tools()).tools
                discovery = (perf_counter() - connected) * 1000
                assert {tool.name for tool in tools} == {
                    "list_versions",
                    "search_documentation",
                    "query_evidence",
                    "compare_api",
                    "check_calls",
                    "verify_citation",
                }
                # Read the child's instrumentation without changing its file offset.
                pid = next(
                    json.loads(row)["pid"]
                    for row in (work / "server.stderr").read_text().splitlines()
                    if row.startswith('{"pid"')
                )
                rss.append(_rss(pid))

                async def call(tool: str, args: dict[str, Any], label: str = "") -> dict[str, Any]:
                    nonlocal calls
                    instant = perf_counter()
                    response = await client.call_tool(tool, args)
                    samples.setdefault(label or tool, []).append((perf_counter() - instant) * 1000)
                    assert not response.is_error
                    instant = perf_counter()
                    encoded = response.model_dump_json(by_alias=True)
                    assert (
                        CallToolResult.model_validate_json(encoded).structured_content
                        == response.structured_content
                    )
                    serialization.append((perf_counter() - instant) * 1000)
                    calls += 1
                    result: dict[str, Any] = response.structured_content
                    return result

                evidence = None
                if actual:
                    cold = await call(
                        "query_evidence", {**scope, "query": _HTTPX_QUESTION}, "cold_query"
                    )
                    assert cold["verdict"] == "SUFFICIENT_EVIDENCE" and cold["evidence"]
                    evidence = cold["evidence"][0]["occurrences"][0]
                    rss.append(_rss(pid))
                    unavailable = await call(
                        "query_evidence",
                        {**scope, "version": "999.0", "query": _HTTPX_QUESTION},
                        "unavailable_query",
                    )
                    assert unavailable["verdict"] == "VERSION_UNAVAILABLE"
                    abstain = await call(
                        "query_evidence", {**scope, "query": _UNANSWERABLE}, "abstention"
                    )
                    assert abstain["verdict"] == "INSUFFICIENT_EVIDENCE" and not abstain["evidence"]
                    passes = rounds or 5
                else:
                    passes = rounds or 18
                for _ in range(passes):
                    inventory = await call("list_versions", {"package": package})
                    assert len(inventory["versions"]) == 2
                    comparison = await call("compare_api", compare_args)
                    assert any(
                        change["label"] == "PARAMETER_REMOVED" for change in comparison["changes"]
                    )
                    if actual:
                        subjects = {
                            change["subject"]
                            for change in comparison["changes"]
                            if change["label"] == "PARAMETER_REMOVED"
                        }
                        assert subjects == {"httpx.Client.app", "httpx.Client.proxies"}
                    candidate = evidence or comparison["to"]["evidence"][0]
                    args = {
                        **scope,
                        "reference": candidate["reference"],
                        "quote": candidate["quote"],
                    }
                    verified = await call("verify_citation", args)
                    assert verified["citation_status"] == "verified"
                    if actual:
                        warm = await call("query_evidence", {**scope, "query": _HTTPX_QUESTION})
                        assert warm == cold
                    rss.append(_rss(pid))
                replay = await call(
                    "verify_citation", {**args, "version": old}, "wrong_version_citation"
                )
                assert replay["citation_status"] == "invalid"
                ended = perf_counter()
        shutdown = (perf_counter() - ended) * 1000
    reports = [
        json.loads(line)
        for line in (work / "server.stderr").read_text().splitlines()
        if line.startswith("{")
    ]
    assert before == sha256(database.read_bytes()).digest()
    assert any("maxrss" in item for item in reports), "server must execute shutdown finalizers"
    cli_compare, cli_compare_ms = _cli(database, models, "compare", package, old, new, symbol)
    assert cli_compare == comparison
    cli_query_ms = None
    if actual:
        cli_query, cli_query_ms = _cli(
            database, models, "query", package, _HTTPX_QUESTION, "--version", new
        )
        assert cli_query == cold
    return {
        "protocol": protocol,
        "calls": calls,
        "server_spawn_ms": (spawned - start) * 1000,
        "initialization_ms": (connected - spawned) * 1000,
        "discovery_ms": discovery,
        "shutdown_ms": shutdown,
        "tool_ms": {name: _stats(rows) for name, rows in samples.items()},
        "serialization_roundtrip_ms": _stats(serialization),
        "rss_kib_series": rss,
        "server_peak_rss_native_units": next(
            item["maxrss"] for item in reports if "maxrss" in item
        ),
        "loads": [item["loaded"] for item in reports if "loaded" in item],
        "cli_compare_ms": cli_compare_ms,
        "cli_cold_query_ms": cli_query_ms,
        "data_unchanged": True,
    }


# Client owns the protocol session. The outer SDK transport scope lets us time the
# subprocess spawn separately from negotiation without wrapping server requests.
@asynccontextmanager
async def _borrow(streams: tuple[Any, Any]) -> AsyncIterator[tuple[Any, Any]]:
    yield streams


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "_child":
        _child(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--httpx-index", type=Path)
    parser.add_argument("--model-root", type=Path)
    parser.add_argument("--rounds", type=int, help="number of mixed rounds, from 1 to 60")
    args = parser.parse_args()
    if (args.httpx_index is None) != (args.model_root is None):
        parser.error("provide --httpx-index and --model-root together")
    if args.rounds is not None and not 1 <= args.rounds <= 60:
        parser.error("provide 1 to 60 mixed rounds")
    actual = args.httpx_index is not None
    db = args.httpx_index or _fixture(args.work)
    root = args.model_root or args.work / "models"
    output = asyncio.run(measure(args.work, db, root, actual, args.rounds))
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
