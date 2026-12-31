"""Exercise a disposable tool installation, including the public catalogue on request."""

import argparse
import importlib.metadata
import importlib.util
import json
import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from refbound.database import connection
from refbound.discover import search
from refbound.registry import CATALOGUE
from refbound.store import inspect, verify_citation
from refbound.workspace import change


def inventory() -> None:
    packages = {d.metadata["Name"].lower() for d in importlib.metadata.distributions()}
    assert packages.isdisjoint({"fastembed", "pillow"})
    assert not importlib.util.find_spec("PIL") and not importlib.util.find_spec("fastembed")
    assert {"numpy", "onnxruntime", "tokenizers", "refbound"} <= packages
    print(len(packages), "installed distributions. Pillow and FastEmbed absent.")


def registry() -> None:
    # Separate homes prevent one pin from satisfying another's smoke query.
    count = 0
    for library in CATALOGUE:
        for release in library.releases:
            with TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                os.environ["REFBOUND_HOME"] = str(root)
                pin = f"{library.package}@{release.version}"
                change(pin, "add")
                db = root / "library.sqlite3"
                with connection(db) as conn:
                    inspect(conn)
                result = search(release.smoke_query, pin, mode="bm25", limit=1)
                assert result.scope and result.scope.commit == release.commit
                assert result.scope.repository == library.repository
                assert result.scope.version == release.version
                hit = result.evidence[0].occurrences[0]
                assert hit.reference is not None
                assert hit == verify_citation(
                    db, library.package, release.version, hit.reference, hit.quote
                )
                count += 1
                print(pin, release.commit, "verified", flush=True)
    assert count == 33
    print(count, "catalogue snapshots verified")


def upgraded() -> None:
    cli = str(Path(sys.executable).with_name("refbound"))

    def call(*args: str) -> str:
        return subprocess.check_output([cli, *args], text=True, timeout=30)

    pin = "httpx@0.28.1"
    result = json.loads(
        call("search", "connection pooling", "--mode", "bm25", "--pin", pin, "--json")
    )
    assert result["scope"]["version"] == "0.28.1" and result["evidence"]
    info = json.loads(call("api", "httpx.Client", "--parameter", "timeout", "--pin", pin, "--json"))
    assert info["status"] == "DECLARED"
    assert info["declaration"]["default"] == "DEFAULT_TIMEOUT_CONFIG"
    assert info["endpoint"]["scope"]["commit"] == result["scope"]["commit"]
    assert info["endpoint"]["evidence"]
    # Use a PTY to exercise the interactive command path in a non-interactive CI job.
    master, slave = pty.openpty()
    try:
        with subprocess.Popen([cli, "--plain"], stdin=slave, stdout=slave, stderr=slave) as proc:
            try:
                os.write(
                    master,
                    b"/use httpx@0.28.1\n/pins\n/api httpx.Client --parameter timeout\n/exit\n",
                )
                out = bytearray()
                deadline = time.monotonic() + 30
                while b"DEFAULT_TIMEOUT_CONFIG" not in out:
                    if time.monotonic() >= deadline or len(out) > 65536:
                        raise AssertionError("workspace did not report the declared default")
                    if select.select([master], [], [], 0.5)[0]:
                        out.extend(os.read(master, 4096))
                    elif proc.poll() is not None:
                        raise AssertionError("workspace exited before lookup")
                assert proc.wait(timeout=10) == 0
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        os.close(slave)
        os.close(master)
    print("Managed workspace and static declaration verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", action="store_true")
    parser.add_argument("--upgraded", action="store_true")
    args = parser.parse_args()
    inventory()
    if args.upgraded:
        upgraded()
    if args.registry:
        registry()
