"""Record a public demo from fresh, pinned HTTPX indexes and a development probe."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from m4_api import _HTTPX as PINS

QUESTIONS = (
    "How do I configure HTTP basic authentication on a client?",
    "How do I configure connection pool size limits?",
)
CALLS = {
    "Legacy proxy mapping": "import httpx\n\nclient = httpx.Client(proxies={})\n",
    "Legacy application shortcut": ("import httpx\n\nclient = httpx.Client(app=application)\n"),
    "Explicit proxy": 'import httpx\n\nclient = httpx.Client(proxy="http://localhost:8080")\n',
    "Dynamic options": "import httpx\n\nclient = httpx.Client(**options)\n",
}


def cli(db: Path, *args: str, stdin: str | None = None) -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, "-m", "refbound", "--db", str(db), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if not result.stdout:
        raise RuntimeError(f"Refbound {args[0]} failed: {result.stderr}")
    data: dict[str, Any] = json.loads(result.stdout)
    expected_code = 0
    if args[0] == "check-calls":
        expected_code = {"breaking": 3, "inconclusive": 4, "binds-both": 0}[data["verdict"]]
    if result.returncode != expected_code:
        raise RuntimeError(f"Refbound {args[0]} failed: {result.stderr or data}")
    return data


def citation(db: Path, item: dict[str, Any], expected_commit: str) -> dict[str, Any]:
    ref = item["reference"]
    assert ref["commit"] == expected_commit
    replay = cli(
        db, "verify-citation", "httpx", "--version", ref["version"], "-", stdin=json.dumps(item)
    )
    assert replay["citation_status"] == "verified" and replay["citation"] == item
    return {"reference": ref, "quote": item["quote"], "verification": replay["citation_status"]}


def record(db: Path, repo: Path, smoke: Path) -> dict[str, Any]:
    cli(db, "init")
    commits = dict(PINS)
    for version, commit in PINS:
        cli(
            db,
            "ingest",
            "--repo",
            str(repo),
            "--repository",
            "encode/httpx",
            "--ref",
            commit,
            "--package",
            "httpx",
            "--version",
            version,
        )
        cli(
            db,
            "build-api",
            "httpx",
            "--version",
            version,
            "--repo",
            str(repo),
            "--import-package",
            "httpx",
        )
    queries = {}
    for version in (*commits, "99.0"):
        results = []
        for question in QUESTIONS:
            row = cli(
                db,
                "query",
                "httpx",
                question,
                "--version",
                version,
                "--mode",
                "bm25-scoped",
                "--limit",
                "3",
            )
            resolved_commit = commits.get(version)
            if resolved_commit is None:
                assert row["verdict"] == "VERSION_UNAVAILABLE" and not row["evidence"]
            else:
                assert row["scope"]["commit"] == resolved_commit
                assert row["scope"]["version"] == version
                assert row["evidence"]
            results.append(
                {
                    "verdict": row["verdict"],
                    "sufficiency": row["sufficiency"],
                    "passages": [
                        {"rank": hit["final_rank"], **citation(db, item, commits[version])}
                        for hit in row["evidence"]
                        for item in hit["occurrences"][:1]
                    ],
                }
            )
        queries[version] = results
    upgrades = {}
    for old, old_commit in PINS:
        for new, new_commit in PINS:
            if old == new:
                continue
            symbols = ("httpx.Client", "httpx.AsyncClient")
            report = cli(db, "audit", "httpx", old, new, *symbols)
            comparisons = []
            for row in report["results"]:
                comparison = row["comparison"]
                declarations = []
                for side, commit in (("from", old_commit), ("to", new_commit)):
                    signature = next(
                        item
                        for item in comparison[side]["evidence"]
                        if item["reference"]["role"] == "signature"
                    )
                    declarations.append(citation(db, signature, commit))
                comparisons.append(
                    {
                        "symbol": comparison["symbol"],
                        "changes": comparison["changes"],
                        "declarations": declarations,
                    }
                )
            calls = {}
            for name, code in CALLS.items():
                result = cli(
                    db,
                    "check-calls",
                    "httpx",
                    old,
                    new,
                    "--import-package",
                    "httpx",
                    "-",
                    stdin=code,
                )
                assert result["scope_from"]["commit"] == old_commit
                assert result["scope_to"]["commit"] == new_commit
                calls[name] = {
                    "code": code,
                    "verdict": result["verdict"],
                    "findings": result["findings"],
                }
            upgrades[f"{old}:{new}"] = {"comparisons": comparisons, "calls": calls}
    abstention = json.loads((smoke / "answer-4.json").read_text())
    assert abstention["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert not abstention["claims"] and not abstention["citations"]
    return {
        "commits": commits,
        "questions": QUESTIONS,
        "queries": queries,
        "upgrades": upgrades,
        "abstention": {key: abstention[key] for key in ("verdict", "unsupported")},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("httpx_repo", type=Path)
    parser.add_argument("ask_smoke_output", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="refbound-site-") as work:
        output = record(Path(work) / "demo.sqlite", args.httpx_repo, args.ask_smoke_output)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
