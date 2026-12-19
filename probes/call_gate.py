"""Measure the installed call gate, preserving every timing and verdict."""

import argparse
import json
import os
import platform
import resource
import statistics
import subprocess
import time
from pathlib import Path

_OLD = "609df7ecc0f7cb10a1c998aa9c269bba77337c5f"
_NEW = "26d48e0634e6ee9cdc0533996db289ce4b430177"
_SOURCE = """import httpx as http
from httpx import AsyncClient
http.Client(proxies={"all://": "http://example.invalid"})
AsyncClient(app=local_app)
http.Client(timeout=1.0)
http.Client(**settings)
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=30)
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error("provide 1 to 1000 samples")
    executable = str(args.binary.resolve(strict=True))
    command = [
        executable,
        "--db",
        str(args.database.resolve(strict=True)),
        "check-calls",
        "httpx",
        "0.27.2",
        "0.28.1",
        "--import-package",
        "httpx",
        "--from-commit",
        _OLD,
        "--to-commit",
        _NEW,
        "-",
    ]
    warm_ms: list[float] = []
    original = b""
    for sample in range(args.samples + 1):
        start = time.perf_counter_ns()
        result = subprocess.run(command, input=_SOURCE.encode(), capture_output=True, timeout=20)
        elapsed = (time.perf_counter_ns() - start) / 1_000_000
        assert result.returncode == 3, result.stderr
        if sample == 0:
            original = result.stdout
            report = json.loads(original)
            assert [item["verdict"] for item in report["findings"]] == [
                "breaking",
                "breaking",
                "binds-both",
                "unknown",
            ]
        else:
            assert result.stdout == original
            warm_ms.append(elapsed)
    samples = sorted(warm_ms)
    print(
        json.dumps(
            {
                "platform": platform.platform(),
                "version": subprocess.check_output([executable, "--version"], text=True).strip(),
                "warm_count": len(samples),
                "median_ms": statistics.median(samples),
                "p95_ms": samples[(95 * len(samples) + 99) // 100 - 1],
                "samples_ms": warm_ms,
                "maximum_child_rss_bytes": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
                * (1 if platform.system() == "Darwin" else 1024),
                "cpu_count": os.cpu_count(),
                "findings": json.loads(original)["findings"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
