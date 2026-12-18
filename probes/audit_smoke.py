"""Compare fresh CLI processes on the same M4 indexes, without retrieval or inference."""

import argparse
import json
import os
import subprocess
import sys
from math import ceil
from pathlib import Path
from time import perf_counter
from typing import Any

from m4_api import _HTTPX

from refbound.application import citation_input, verify_index

_ROUNDS = 20


def _cli(src: Path, db: Path, *args: str) -> bytes:
    return subprocess.run(
        [sys.executable, "-m", "refbound", "--db", str(db), *args],
        env={**os.environ, "PYTHONPATH": str(src)},
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout


def _times(samples: list[float]) -> dict[str, float]:
    warm = sorted(samples[1:])
    return {
        "first_ms": samples[0],
        "p50_ms": warm[ceil(0.5 * len(warm)) - 1],
        "p95_ms": warm[ceil(0.95 * len(warm)) - 1],
    }


def measure(
    baseline: Path, db: Path, package: str, versions: tuple[str, str], symbols: tuple[str, ...]
) -> dict[str, Any]:
    candidate = Path(__file__).resolve().parents[1] / "src"
    assert (baseline / "refbound/cli.py").is_file() and baseline != candidate
    batch: list[float] = []
    singles: list[float] = []
    original = b""
    for i in range(_ROUNDS + 1):
        for audit in (False, True) if i % 2 == 0 else (True, False):
            start = perf_counter()
            if audit:
                raw = _cli(candidate, db, "audit", package, *versions, *symbols)
                batch.append((perf_counter() - start) * 1000)
            else:
                rows = [_cli(baseline, db, "compare", package, *versions, name) for name in symbols]
                singles.append((perf_counter() - start) * 1000)
        if i == 0:
            original = raw
        assert raw == original
        report = json.loads(raw)
        assert [r["comparison"] for r in report["results"]] == [json.loads(row) for row in rows]

    # Repeated reports are byte-identical. Replay every citation once, outside the timer.
    bindings = json.loads(_cli(candidate, db, "list"))["bindings"]
    pins = {row["version"]: row["commit"] for row in bindings if row["package"] == package}
    if package == "httpx":
        assert pins == dict(_HTTPX)
    verified = 0
    for result in report["results"]:
        for side, pin in zip(("from", "to"), versions, strict=True):
            endpoint = result["comparison"][side]
            scope = endpoint["scope"]
            assert (scope["package"], scope["version"], scope["commit"]) == (
                package,
                pin,
                pins[pin],
            )
            for item in endpoint["evidence"]:
                ref, quote = citation_input(item["reference"], item["quote"])
                assert (ref.package, ref.version, ref.commit) == (package, pin, pins[pin])
                assert verify_index(db, package, pin, ref, quote)["citation_status"] == "verified"
                verified += 1
    assert verified
    return {
        "package": package,
        "symbols": symbols,
        "warm_rounds": _ROUNDS,
        "compare_ms_per_list": _times(singles),
        "audit_ms_per_list": _times(batch),
        "verified": verified,
        "summary": report["summary"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_src", type=Path)
    parser.add_argument("indexes", type=Path)
    args = parser.parse_args()
    for name, package, versions, symbols in (
        (
            "synthetic",
            "fixture-api-dist",
            ("1", "2"),
            (
                "fixture_api.removed_named",
                "fixture_api.stable",
                "fixture_api.dynamic.guarded",
                "fixture_api.disappears",
            ),
        ),
        (
            "httpx",
            "httpx",
            ("0.27.2", "0.28.1"),
            ("httpx.Client", "httpx.AsyncClient", "httpx.Timeout", "httpx.main"),
        ),
    ):
        results = measure(
            args.base_src.resolve(), args.indexes / f"{name}.sqlite", package, versions, symbols
        )
        print(json.dumps(results, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
