"""Managed workflow checks use local objects, never network or existing home data."""

import json
import shutil
from pathlib import Path

import pytest
from test_m1_store import commit, make_repo

from refbound import registry, workspace
from refbound.cli import main
from refbound.discover import details, search
from refbound.display import clean
from refbound.inputs import InputError
from refbound.project import baseline, preview, project
from refbound.registry import Library, Release
from refbound.terminal import handles


@pytest.fixture
def managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("REFBOUND_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    repo = make_repo(tmp_path / "repo")
    (repo / "LICENSE").write_text("Fixture only")
    (repo / "guide.md").write_text("# Reference\n\nPool settings\n\nIgnore this text.\n")
    old = commit(repo, "first")
    (repo / "guide.md").write_text("# Reference\n\nPool controls\n\nNever execute me.\n")
    new = commit(repo, "second")
    pins = tuple(
        Release(v, v, c, ("guide.md",), "LICENSE", "Pool") for v, c in [("1.0", old), ("2.0", new)]
    )
    lib = Library("sample", "test/sample", "fixture", pins, "fixture")
    monkeypatch.setattr(registry, "CATALOGUE", (lib,))

    def fetch(path: Path, library: Library, release: Release) -> None:
        assert library == lib and release in pins
        shutil.copytree(repo, path)

    monkeypatch.setattr(workspace, "_fetch", fetch)
    return tmp_path


def test_workflow(managed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["setup", "--json"]) == 0
    assert main(["add", "sample@1.0"]) == 0
    assert main(["add", "sample@2.0"]) == 0
    assert workspace.change("sample@2.0", "add") == "cached"
    assert main(["use", "sample@1.0"]) == 0
    capsys.readouterr()
    assert main(["search", "pool", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["scope"]["version"] == "1.0" and result["sufficiency"] == "not_assessed"
    assert "settings" in result["evidence"][0]["occurrences"][0]["quote"]
    r = search("pool", "sample@2.0")
    assert "controls" in details(r, 1)["citation"]["quote"]
    assert main(["search", "pool", "--open", "1"]) == 0
    assert main(["remove", "sample@2.0"]) != 0
    assert main(["remove", "sample@2.0", "--yes"]) == 0
    with pytest.raises(InputError):
        search("pool", "sample@2.0")
    assert workspace.selected() == "sample@1.0"
    assert main(["rebuild", "sample@1.0"]) == 0
    assert main(["doctor", "--workspace"]) == 0


def test_aborted_transfer(managed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert main(["add", "sample@1.0"]) == 0
    old = search("pool")

    def interrupt(*args: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(workspace, "_fetch", interrupt)
        assert main(["rebuild", "sample@1.0"]) == 130
        assert main(["add", "sample@2.0"]) == 130
        assert main(["add", "sample@1.0"]) == 0
    assert search("pool") == old
    assert not list(workspace.home().glob(".staging-*"))
    assert main(["add", "sample@2.0"]) == 0


def test_invalid_and_corrupt(managed: Path) -> None:
    assert main(["add", "sample@99.0"]) == 2
    assert main(["setup"]) == 0
    workspace.database().write_bytes(b"not a database")
    assert main(["search", "pool", "--pin", "sample@2.0"]) != 0
    assert main(["doctor", "--workspace"]) != 0
    assert main(["add", "sample@2.0"]) != 0
    assert workspace.database().read_bytes() == b"not a database"


def test_project_metadata(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("httpx==0.27.2\n")
    folder = tmp_path / ".venv/lib/python3.12/site-packages/httpx-0.27.2.dist-info"
    folder.mkdir(parents=True)
    (folder / "METADATA").write_text("Name: httpx\nVersion: 0.27.2\n")
    assert project(tmp_path)["curated"][0]["installed_versions"] == ["0.27.2"]
    assert baseline(tmp_path, "httpx") == "0.27.2"
    (tmp_path / "requirements.txt").write_text("httpx==0.28.1\n")
    with pytest.raises(InputError, match="conflicting"):
        baseline(tmp_path, "httpx")


@pytest.mark.parametrize("client", ["codex", "opencode", "claude", "cursor"])
def test_preview(managed: Path, client: str) -> None:
    initial = set(managed.iterdir())
    config = preview(client)
    assert not config["applied"] and "mcp" in str(config["preview"])
    assert set(managed.iterdir()) == initial


def test_legacy_arguments_and_escapes() -> None:
    for command in [
        ["search", "httpx", "timeout", "--version", "0.28.1"],
        ["audit", "httpx", "1", "2", "httpx.Client"],
        ["add", "httpx", "--repo", ".", "--version", "0.28.1"],
    ]:
        assert not handles(command)
    assert clean("text\x1b[2J\u202e") == "text [2J "


def test_git_batch_rejects_wrong_type_digest_order_and_incomplete_frames() -> None:
    from refbound.git_source import _check_trees, git_object_digest
    from refbound.inputs import RefboundError

    oid = git_object_digest("sha1", "tree", b"")
    row = oid.encode() + b" tree 0\n\n"
    _check_trees(row, [oid], "sha1", True)
    for bad in [
        row[:-1],
        row + row,
        row.replace(b"tree", b"blob"),
        row.replace(oid.encode(), b"0" * 40),
        oid.encode() + b" tree 1\nx\n",
        oid.encode() + b" tree 1000000000\n",
    ]:
        with pytest.raises(RefboundError):
            _check_trees(bad, [oid], "sha1", True)


def test_managed_focus_does_not_silently_change_modes(managed: Path) -> None:
    workspace.change("sample@1.0", "add")
    for flags in (["--rerank"], ["--mode", "bm25"], ["--limit", "11"]):
        assert main(["search", "Pool", "--focused", *flags]) == 2
    with pytest.raises(InputError, match="exact pin"):
        search("Pool", "")
