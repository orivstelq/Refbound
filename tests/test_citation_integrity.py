"""Synthetic controls for the citation wire format and exact-version store."""

import json
import sqlite3
from pathlib import Path

import pytest

from refbound.application import decode_json
from refbound.cli import _citation_input
from refbound.database import connection, initialize
from refbound.inputs import InputError, RefboundError
from refbound.mcp_server import _decode_frame
from refbound.store import list_versions, lookup_version


@pytest.mark.parametrize(
    "raw",
    [
        b'{"quote":"A","quote":"B"}',
        b'{"reference":{"version":"1","version":"2"}}',
        b'{"quote":"\\udfff"}',
        b'{"\\ud800":"key"}',
        b'{"value":NaN}',
        b'{"value":1e999}',
        b'{"quote":"\xff"}',
    ],
)
def test_wire_inputs_reject_ambiguous_values(tmp_path: Path, raw: bytes) -> None:
    with pytest.raises(ValueError):
        decode_json(raw.decode("utf-8"))
    assert _decode_frame(raw) == "{\n"
    path = tmp_path / "citation.json"
    path.write_bytes(raw)
    with pytest.raises(InputError):
        _citation_input(str(path))


def test_wire_input_preserves_verbatim_text() -> None:
    value = {"quote": "東京\r\n\U0001d11e", "reference": {"version": "1.0"}}
    line = json.dumps(value)
    assert decode_json(line) == value
    assert _decode_frame(line.encode()) == line


def test_inconsistent_stored_version_fails_lookup_and_inventory(tmp_path: Path) -> None:
    path = tmp_path / "index.sqlite"
    initialize(path)
    with connection(path, "rw") as db:
        db.execute("INSERT INTO repositories VALUES (1, 'fixture/docs')")
        db.execute("INSERT INTO snapshots VALUES (1, 1, ?)", ("a" * 40,))
        db.execute(
            "INSERT INTO version_bindings VALUES "
            "('docs','1','1.0',1,'v1','refs/tags/v1','local_git_assertion')"
        )
        scope = lookup_version(db, "docs", "1.0.0")
        assert scope is not None and scope.version == "1.0"
        assert list_versions(db) == [scope]
        db.execute("UPDATE version_bindings SET version='2.0'")
    with connection(path) as db:
        with pytest.raises(RefboundError, match="noncanonical version binding"):
            lookup_version(db, "docs", "1")
        with pytest.raises(RefboundError, match="noncanonical version binding"):
            list_versions(db)


@pytest.mark.parametrize("api", [False, True])
def test_incomplete_database_refused_before_use(tmp_path: Path, api: bool) -> None:
    path = tmp_path / "incomplete.sqlite"
    initialize(path, api=api)
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE chunks")
    with pytest.raises(RefboundError, match="required Refbound base tables"), connection(path):
        pytest.fail("opened a store with a missing core table")


def test_citation_checks_supplied_display_fields(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from dataclasses import asdict
    from hashlib import sha256

    from test_m1_store import commit, make_repo

    from refbound.cli import main
    from refbound.inputs import Limits
    from refbound.store import citations, ingest, verify_citation

    repo = make_repo(tmp_path / "source")
    (repo / "guide.md").write_bytes(b"# Guide\n\n## Setup\n\nInstall this.\n")
    commit(repo, "fixture")
    path = tmp_path / "index.sqlite"
    initialize(path)
    binding = ingest(path, repo, "fixture/guide", "main", "guide", "1.0", Limits())
    with connection(path) as db:
        _, (citation,) = citations(db, binding, sha256(b"Install this.\n").hexdigest(), 1, None)
    assert citation.reference is not None
    citation_path = tmp_path / "export.json"
    args = ["--db", str(path), "verify-citation", "guide", "--version", "1", str(citation_path)]
    exported = asdict(citation)
    for payload in (exported, {"quote": citation.quote, "reference": exported["reference"]}):
        citation_path.write_text(json.dumps(payload), encoding="utf-8")
        assert main(args) == 0
        assert json.loads(capsys.readouterr().out)["citation_status"] == "verified"
    citation_path.write_text('{"quote":"different",' + json.dumps(exported)[1:], encoding="utf-8")
    assert main(args) == 2
    assert json.loads(capsys.readouterr().out)["diagnostics"][0]["code"] == "CITATION_INPUT_INVALID"
    for key, altered in [
        ("headings", []),
        ("source_path", "other.md"),
        ("end_byte", float(citation.end_byte)),
        ("citation_status", "unverified"),
        ("unrecognized", "extra"),
    ]:
        citation_path.write_text(json.dumps({**exported, key: altered}), encoding="utf-8")
        assert main(args) == 1
        assert json.loads(capsys.readouterr().out)["citation_status"] == "invalid"
    with connection(path, "rw") as db:
        db.execute("UPDATE headings SET title='Other' WHERE title='Guide'")
        db.execute("UPDATE occurrences SET heading_text=replace(heading_text,'Guide','Other')")
    with pytest.raises(RefboundError, match="indexed headings differ"):
        verify_citation(path, "guide", "1", citation.reference, citation.quote)
