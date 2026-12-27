"""Repeat the local pointer experiment using only saved development retrieval."""

import argparse
import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Any

from evidence_plan import choose, context
from plan_replay import DEVELOPMENT, restore
from semantic_answers import runtime

from refbound.inputs import RefboundError


def record(port: int, indexes: Path, case: dict[str, Any], line: bytes) -> dict[str, Any]:
    # The reference spans and expected behavior stay on the host.
    result: dict[str, Any] = {"id": case["id"], "base": sha256(line).hexdigest()}
    start = monotonic()
    try:
        parents = restore(indexes, case, json.loads(line))
        _, bank = context(parents)
        result["included"] = sorted({b.citation for b in bank.values()})
        result["blocks"] = len(bank)
        decisions = choose(port, case["package"], case["version"], case["question"], parents)
        result["plan"] = [asdict(d) for d in decisions]
    except (OSError, ValueError, RefboundError, KeyError, TypeError) as error:
        result["error"] = str(error)
    result["seconds"] = monotonic() - start
    return result


def run(
    manifest: Path,
    indexes: Path,
    baseline: Path,
    server: Path,
    model: Path,
    output: Path,
    *,
    metal: bool,
) -> None:
    raw = manifest.read_bytes()
    if sha256(raw).hexdigest() != DEVELOPMENT:
        raise ValueError("expected the separate ten-library development manifest")
    with (
        baseline.open("rb") as saved,
        output.open("x", encoding="utf-8") as target,
        runtime(server, model, output.with_suffix(".server.log"), "auto" if metal else "0") as port,
    ):
        for source, line in zip(raw.splitlines(), saved, strict=True):
            print(
                json.dumps(record(port, indexes, json.loads(source), line)), file=target, flush=True
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "indexes", "baseline", "server", "model", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--metal", action="store_true")
    args = parser.parse_args()
    run(**vars(args))
