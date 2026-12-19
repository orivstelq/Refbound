"""Exercise the real local CLI against two original development snapshots."""

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from refbound.policy import DEFAULT_POLICY, digest_json, load_policy

QUESTION = "What is the default request timeout?"
DOCUMENTS = {
    "1": "The default request timeout for a Lantern client is 5 seconds.\n",
    "2": "The default request timeout for a Lantern client is 30 seconds.\n",
}
LOGGING = "Lantern can write logs to a file.\n"
CASES = (
    ("1", QUESTION, "SUFFICIENT_EVIDENCE"),
    ("2", QUESTION, "SUFFICIENT_EVIDENCE"),
    ("2", QUESTION + " How many retries?", "PARTIAL_EVIDENCE"),
    ("2", "How do I enable encryption?", "INSUFFICIENT_EVIDENCE"),
    ("3", QUESTION, "VERSION_UNAVAILABLE"),
)


@dataclass(frozen=True)
class Evaluation:
    claims: int
    integrity_failures: int
    grounding_failures: int


def evaluate(
    answer: dict[str, Any], verified: set[str], support: dict[tuple[str, str], bool]
) -> Evaluation:
    """Score reviewed claim/reference pairs independently of CLI citation replay."""
    integrity = grounding = 0
    for claim in answer["claims"]:
        source = answer["citations"][claim["citation_id"]]
        reference = source["reference"]["reference_id"]
        integrity += reference not in verified
        # Missing reviews must never be counted as successes.
        grounding += not support[claim["text"], reference]
    return Evaluation(len(answer["claims"]), integrity, grounding)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        env={
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_DATE": "2025-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": "2025-01-01T00:00:00Z",
        },
        text=True,
        timeout=15,
    ).strip()


def smoke(work: Path, models: Path) -> None:
    policy = load_policy(DEFAULT_POLICY.with_name("minilm-v1.json"))
    assert policy.calibration_digest == digest_json([DOCUMENTS, LOGGING, CASES])
    work.mkdir(parents=True, exist_ok=True)
    repo = work / "source"
    repo.mkdir()
    _git(repo, "init", "-q", "--initial-branch=main", "--object-format=sha1")
    _git(repo, "config", "user.name", "Development fixture")
    _git(repo, "config", "user.email", "fixture@example.invalid")
    config = work / "ask.toml"
    config.write_text(
        '[index]\npath = "ask.sqlite"\n[reranker]\nprofile = "minilm-v1"\n'
        '[generator]\nmodel = "smollm2-1.7b-q4"\n'
    )

    def cli(*args: str, stdin: str | None = None) -> dict[str, Any]:
        command = [
            sys.executable,
            "-m",
            "refbound",
            "--model-root",
            str(models),
            "--config",
            str(config),
            *args,
        ]
        data = subprocess.check_output(command, input=stdin, text=True, timeout=120)
        result: dict[str, Any] = json.loads(data)
        return result

    cli("init")
    commits = {}
    for pin, text in DOCUMENTS.items():
        (repo / "client.md").write_text(text)
        (repo / "logging.md").write_text(LOGGING)
        _git(repo, "add", "client.md", "logging.md")
        _git(repo, "commit", "-qm", pin)
        commit = _git(repo, "rev-parse", "HEAD")
        commits[pin] = commit
        cli(
            "ingest",
            "--repo",
            str(repo),
            "--repository",
            "example/lantern",
            "--ref",
            commit,
            "--package",
            "lantern",
            "--version",
            pin,
        )
        cli("build-vectors", "lantern", "--version", pin)

    errors = 0
    for index, (pin, question, expected) in enumerate(CASES, 1):
        start = perf_counter()
        answer = cli("ask", "lantern", question, "--version", pin, "--json")
        elapsed = round(perf_counter() - start, 3)
        (work / f"answer-{index}.json").write_text(json.dumps(answer, indent=2) + "\n")
        verified = set()
        for source in answer["citations"].values():
            ref = source["reference"]
            assert (ref["package"], ref["version"], ref["commit"]) == (
                "lantern",
                pin,
                commits[pin],
            )
            replay = cli(
                "verify-citation", "lantern", "--version", pin, "-", stdin=json.dumps(source)
            )
            assert replay["citation_status"] == "verified" and replay["citation"] == source
            verified.add(ref["reference_id"])
        # These exact pairs are the reviewed synthetic facts. A new phrasing needs review.
        support = {
            (text.strip(), source["reference"]["reference_id"]): source["quote"] == text
            for source in answer["citations"].values()
            for text in DOCUMENTS.values()
        }
        scores = evaluate(answer, verified, support)
        print(pin, question, answer["verdict"], elapsed, scores, flush=True)
        print(answer["claims"], answer["unsupported"], flush=True)
        errors += answer["verdict"] != expected
        errors += scores.integrity_failures + scores.grounding_failures
        accepted = expected in {"SUFFICIENT_EVIDENCE", "PARTIAL_EVIDENCE"}
        errors += bool(answer["claims"]) != accepted
        if accepted:
            errors += [c["text"] for c in answer["claims"]] != [DOCUMENTS[pin].strip()]
        if expected == "PARTIAL_EVIDENCE":
            errors += answer["unsupported"] != ["How many retries"]
    if errors:
        raise SystemExit(f"development checks failed ({errors})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--model-root", type=Path, default=Path(".refbound-models"))
    args = parser.parse_args()
    smoke(args.work, args.model_root)
