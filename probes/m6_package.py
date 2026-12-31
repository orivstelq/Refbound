"""Check a private release install from outside the source checkout."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path, PurePosixPath
from tarfile import open as open_tar
from typing import Any
from zipfile import ZipFile

from mcp import Client, StdioServerParameters

_REQUIRED = {
    "refbound/cli.py",
    "refbound/answer.py",
    "refbound/generator.py",
    "refbound/audit.py",
    "refbound/policies/minilm-v1.json",
    "refbound/policies/minilm-v1-answers.json",
    "refbound/mcp_server.py",
    "refbound/call_gate.py",
    "refbound/caller.py",
    "refbound/demo.py",
    "refbound/registry.py",
    "refbound/repository.py",
    "refbound/migrations/001.sql",
    "refbound/migrations/002.sql",
    "refbound/policies/m3-v1.json",
}
_VERSION = "1.3.0.dev1"
_FORBIDDEN = {
    ".cache",
    ".git",
    ".venv",
    "__pycache__",
    ".env",
    "tokenizer.json",
    "tokenizer_config.json",
    "probes",
    "tests",
    "human-review.jsonl",
}


def _archives(dist: Path) -> None:
    wheel = dist / f"refbound-{_VERSION}-py3-none-any.whl"
    source = dist / f"refbound-{_VERSION}.tar.gz"
    with ZipFile(wheel) as archive:
        wheels = {item.filename for item in archive.infolist()}
        assert len(wheels) == len(archive.infolist())
        assert archive.testzip() is None
        assert _REQUIRED <= wheels
        assert all(
            f"refbound-{_VERSION}.dist-info/licenses/{name}" in wheels
            for name in ("LICENSE", "THIRD_PARTY_NOTICES.md")
        )
    with open_tar(source, "r:gz") as archive:
        members = archive.getmembers()
        assert all(item.isfile() or item.isdir() for item in members)
        assert sum(item.size for item in members) < 1024 * 1024
        sources = {item.name for item in members}
        assert len(sources) == len(members)
        prefix = f"refbound-{_VERSION}/"
        assert {prefix + "src/" + name for name in _REQUIRED} <= sources
        assert {
            prefix + name for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "PKG-INFO")
        } <= sources
    for name in wheels | sources:
        path = PurePosixPath(name)
        assert not path.is_absolute() and ".." not in path.parts
        assert not _FORBIDDEN.intersection(path.parts)
        assert not any(part.startswith((".refbound-models", ".secret")) for part in path.parts)
        assert not any(ext in name.lower() for ext in (".onnx", ".safetensors", ".sqlite", ".pth"))


def _git(path: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "maintenance.auto=false",
            *args,
        ],
        capture_output=True,
        check=True,
        text=True,
        timeout=10,
        env={
            "PATH": os.defpath,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z",
        },
    )
    return result.stdout.strip()


def _refbound(*args: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "refbound", *args],
        capture_output=True,
        check=True,
        text=True,
        timeout=25,
    )
    return result.stdout


async def _mcp(index: Path, citation: dict[str, Any], commit: str) -> None:
    options = StdioServerParameters(
        command=sys.executable, args=["-m", "refbound", "--db", str(index), "mcp"]
    )
    async with Client(options, read_timeout_seconds=10) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == {
            "inspect_dependencies",
            "list_libraries",
            "list_versions",
            "search_documentation",
            "query_evidence",
            "compare_api",
            "check_calls",
            "verify_citation",
        }
        ranked = await client.call_tool(
            "search_documentation",
            {
                "package": "release-sample",
                "version": "1",
                "query": citation["quote"][:48],
                "mode": "bm25",
            },
        )
        assert not ranked.is_error and ranked.structured_content["sufficiency"] == "not_assessed"
        assert (
            ranked.structured_content["evidence"][0]["occurrences"][0]["reference"]["commit"]
            == commit
        )
        rows = await client.call_tool("list_versions", {"package": "release-sample"})
        assert not rows.is_error
        assert rows.structured_content["versions"][0]["commit"] == commit
        result = await client.call_tool(
            "check_calls",
            {
                "package": "release-sample",
                "from_version": "1",
                "to_version": "2",
                "import_package": "release_sample",
                "source": "from release_sample import install\ninstall('a', proxies=None)\n",
            },
        )
        assert not result.is_error and result.structured_content["verdict"] == "breaking"
        assert result.structured_content["declarations"][0]["before"]["evidence"]
        reference = {"reference": citation["reference"], "quote": citation["quote"]}
        for release, status in (("1", "verified"), ("2", "invalid")):
            result = await client.call_tool(
                "verify_citation",
                {
                    "package": "release-sample",
                    "version": release,
                    **reference,
                },
            )
            assert not result.is_error and result.structured_content["citation_status"] == status


def exercise(work: Path, dist: Path | None) -> None:
    installed = distribution("refbound")
    assert installed.version == _VERSION
    assert any(
        ep.name == "refbound" and ep.value == "refbound.cli:main" for ep in installed.entry_points
    )
    assert _REQUIRED <= {str(path) for path in installed.files or ()}
    if dist is not None:
        _archives(dist)

    work.mkdir()
    repository = work / "repo"
    repository.mkdir()
    _git(repository, "init", "--quiet", "--initial-branch=main")
    (repository / "pyproject.toml").write_text('[project]\nname="release-sample"\n')
    index = work / "release.sqlite"
    cfg = ("--db", str(index))
    assert _refbound("--version").strip() == f"refbound {_VERSION}"
    first = json.loads(_refbound("demo"))
    assert first["scope"]["version"] == "2.0"
    assert first["mode"] == "bm25"
    assert "30 seconds" in first["evidence"][0]["occurrences"][0]["quote"]
    initial = json.loads(_refbound(*cfg, "init"))
    assert initial["schema_version"] == 1

    commits = []
    for pin, word, signature in (("1", "red", "item, proxies=None"), ("2", "blue", "item")):
        (repository / "guide.md").write_text(f"# Widget\n\nThe {word} widget is available.\n")
        (repository / "release_sample.py").write_text(
            f"def install({signature}):\n    return item\n"
        )
        _git(repository, "add", ".")
        _git(repository, "commit", "--quiet", "-m", pin)
        commit = _git(repository, "rev-parse", "HEAD")
        commits.append(commit)
        _refbound(
            *cfg,
            "ingest",
            "--repo",
            str(repository),
            "--repository",
            "example/release-sample",
            "--ref",
            commit,
            "--package",
            "release-sample",
            "--version",
            pin,
        )
    doctor = json.loads(_refbound(*cfg, "doctor"))
    assert doctor["database"]["schema_version"] == 1 and doctor["database"]["query_only"]
    response = json.loads(
        _refbound(*cfg, "query", "release-sample", "red widget", "--version", "1", "--mode", "bm25")
    )
    assert response["scope"]["commit"] == commits[0]
    assert all(row["scope"]["version"] == "1" for row in response["evidence"])
    original = response["evidence"][0]["occurrences"][0]
    assert "red widget" in original["quote"] and "blue widget" not in original["quote"]

    for pin in ("1", "2"):
        result = json.loads(
            _refbound(
                *cfg,
                "build-api",
                "release-sample",
                "--version",
                pin,
                "--repo",
                str(repository),
                "--import-package",
                "release_sample",
            )
        )
        assert result["schema_version"] == 2
    compared = json.loads(
        _refbound(*cfg, "compare", "release-sample", "1", "2", "release_sample.install")
    )
    assert len(compared["changes"]) == 1
    assert compared["changes"][0]["label"] == "PARAMETER_REMOVED"
    assert compared["changes"][0]["impact"] == "BREAKING"
    audit = json.loads(
        _refbound(*cfg, "audit", "release-sample", "1", "2", "release_sample.install")
    )
    assert audit["summary"]["breaking_changes"] == 1
    assert audit["results"][0]["comparison"] == compared
    missing = json.loads(
        _refbound(*cfg, "ask", "release-sample", "widget", "--version", "3", "--json")
    )
    assert missing["verdict"] == "VERSION_UNAVAILABLE" and not missing["claims"]
    for citation in (original, compared["from"]["evidence"][0]):
        exported = work / "citation.json"
        exported.write_text(json.dumps(citation))
        verified = json.loads(
            _refbound(*cfg, "verify-citation", "release-sample", "--version", "1", str(exported))
        )
        assert verified["citation_status"] == "verified"

    before = sha256(index.read_bytes()).digest()
    asyncio.run(_mcp(index, original, commits[0]))
    assert sha256(index.read_bytes()).digest() == before
    print(f"Installed Refbound {_VERSION} passed index, citation, audit, ask and stdio checks")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--dist", type=Path)
    args = parser.parse_args()
    exercise(args.work.resolve(), args.dist)


if __name__ == "__main__":
    main()
