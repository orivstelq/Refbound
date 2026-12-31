"""Run once from a fresh REFBOUND_HOME with the installed 1.2 tool on PATH.

This opt-in probe fetches the five named libraries from GitHub. No model calls.
"""

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

CONTRACT = Path(__file__).resolve().parents[1] / "docs/product-contract.md"


def run(*args: str, code: int = 0) -> dict[str, Any]:
    start = time.monotonic()
    process = subprocess.run(["refbound", *args, "--json"], capture_output=True, timeout=300)
    if process.returncode != code:
        raise RuntimeError(f"{args} exited {process.returncode} {process.stderr.decode()[:300]}")
    data: dict[str, Any] = json.loads(process.stdout)
    print(args, round(time.monotonic() - start, 4), shutil.disk_usage(".").free, flush=True)
    return data


def main() -> None:
    home = Path(os.environ["REFBOUND_HOME"])
    if not home.is_absolute() or home.exists():
        raise ValueError("use a fresh absolute REFBOUND_HOME")
    rows = [
        line.strip("|").split(" | ")
        for line in CONTRACT.read_text().splitlines()
        if line.startswith("| ") and "@" in line
    ]
    assert len(rows) == 8
    print("contract", hashlib.sha256(CONTRACT.read_bytes()).hexdigest(), flush=True)
    run("setup")
    pins = {}
    for pin in dict.fromkeys(["httpx@0.27.2", *(r[0].strip() for r in rows), "click@8.1.7"]):
        record = run("add", pin)
        pins[pin] = record["commit"]
        print("index", pin, pins[pin], record["bytes"], flush=True)
    hits = verified = 0
    for raw, question, expected in rows:
        pin = raw.strip()
        package, version = pin.split("@")
        result = run("search", question, "--pin", pin, "--mode", "bm25", "--limit", "10")
        assert result["scope"]["commit"] == pins[pin]
        assert result["scope"]["version"] == version and result["sufficiency"] == "not_assessed"
        paths = []
        for item in result["evidence"]:
            occurrence = item["occurrences"][0]
            ref = occurrence["reference"]
            assert ref["package"] == package and ref["commit"] == pins[pin]
            assert occurrence["citation_status"] == "verified"
            subprocess.run(
                [
                    "refbound",
                    "--db",
                    str(home / "library.sqlite3"),
                    "verify-citation",
                    package,
                    "--version",
                    version,
                    "-",
                ],
                input=json.dumps(occurrence).encode(),
                capture_output=True,
                check=True,
            )
            verified += 1
            paths.append(ref["source_path"])
        print(
            "rank",
            pin,
            expected.strip(),
            paths.index(expected.strip()) + 1 if expected.strip() in paths else "MISS",
            flush=True,
        )
        hits += int(expected.strip() in paths)
    print("file recall", hits, 8, "replayed", verified, flush=True)
    assert not run("search", "zqxxyyinexactunknownterm")["evidence"]
    assert run("doctor", "--workspace")["integrity"] == "ok"
    assert hits >= 6
    example = home / "project"
    example.mkdir()
    os.chdir(example)
    Path("requirements.txt").write_text("httpx==0.27.2\nclick==8.1.7\n")
    program = Path("app.py")
    program.write_text(
        'import httpx\nhttpx.Client(proxies={})\nhttpx.get("url")\n'
        'httpx.Client(**options)\nimport click\nclick.echo("ready")\n'
    )
    files = {p: p.read_bytes() for p in example.iterdir()}
    result = run("audit", "httpx@0.28.1", code=3)
    assert [(x["call"]["line"], x["verdict"]) for x in result["findings"]] == [
        (2, "breaking"),
        (3, "binds-both"),
        (4, "unknown"),
    ]
    assert all(x["path"] == "app.py" for x in result["findings"])
    assert any(
        c["subject"] == "httpx.Client.proxies" and c["label"] == "PARAMETER_REMOVED"
        for d in result["structural_changes"]
        for c in d["changes"]
    )
    for d in result["declarations"]:
        for side, v in [("before", "0.27.2"), ("after", "0.28.1")]:
            proof = d[side]["evidence"]
            assert proof and all(
                c["citation_status"] == "verified"
                and c["reference"]["commit"] == pins["httpx@" + v]
                for c in proof
            )
    other = run("audit", "click@8.2.1")
    assert other["findings"][0]["verdict"] == "binds-both"
    assert files == {p: p.read_bytes() for p in example.iterdir()}
    assert run("add", "httpx@0.28.1")["status"] == "cached"
    assert run("rebuild", "httpx@0.28.1")["commit"] == pins["httpx@0.28.1"]
    run("remove", "httpx@0.27.2", "--yes")
    assert run("search", "pool", "--pin", "httpx@0.28.1")["scope"]["version"] == "0.28.1"
    assert (
        subprocess.run(
            ["refbound", "search", "pool", "--pin", "httpx@0.27.2"], capture_output=True
        ).returncode
        == 2
    )
    print("complete", flush=True)


if __name__ == "__main__":
    main()
