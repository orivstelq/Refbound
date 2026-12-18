"""CLI contract for the read-only, exact-version dependency audit."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from test_m1_store import commit
from test_m4_api import _DIST, _bind, _build, _repo

from refbound.cli import main
from refbound.database import connection

_SYMBOLS = ("demo.changed", "demo.stable", "demo.gone", "demo.maybe", "demo.never")


@pytest.fixture
def index(tmp_path: Path) -> Path:
    repo, module, db = _repo(tmp_path, b"")
    for pin, body in (
        ("1", "def changed(*, option=None): pass\ndef gone(): pass\ndef maybe(): pass\n"),
        ("2", "def changed(): pass\nif enabled:\n    def maybe(): pass\n"),
    ):
        (module / "__init__.py").write_text(body + "def stable(): pass\n")
        _bind(db, repo, commit(repo, pin), pin)
        _build(db, repo, pin)
    return db


def test_audit_preserves_each_comparison_and_citation(
    index: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    before = sha256(index.read_bytes()).digest()
    cfg = ["--db", str(index)]
    pins = [_DIST, "==1", "2"]
    args = [*cfg, "audit", *pins, *_SYMBOLS]
    assert main(args) == 0
    raw = capsys.readouterr().out
    assert main(args) == 0
    assert capsys.readouterr().out == raw
    report = json.loads(raw)
    assert report["schema_version"] == 1 and report["database_schema_version"] == 2
    assert report["requested"] == {
        "package": _DIST,
        "from": "==1",
        "to": "2",
        "symbols": list(_SYMBOLS),
    }
    assert report["resolved"]["from"]["version"] == "1"
    assert report["summary"] == {
        "symbols": 5,
        "breaking_symbols": 2,
        "breaking_changes": 2,
        "needs_review": 5,
        "invalid_symbols": 0,
    }
    results = report["results"]
    assert [r["status"] for r in results] == [
        "BREAKING",
        "UNCHANGED",
        "BREAKING",
        "UNKNOWN",
        "ABSENT",
    ]
    assert "PARTIAL_INVENTORY" in results[1]["review_reasons"]
    absent = results[2]["comparison"]["to"]
    assert absent["absence_basis"] and not absent["evidence"]
    unknown = results[3]["comparison"]["to"]
    assert unknown["status"] == "UNKNOWN" and unknown["absence_basis"] is None
    assert unknown["diagnostics"]
    exported = tmp_path / "citation.json"
    for symbol, row in zip(_SYMBOLS, results, strict=True):
        assert main([*cfg, "compare", *pins, symbol]) == 0
        assert row["comparison"] == json.loads(capsys.readouterr().out)
        for side, version in (("from", "1"), ("to", "2")):
            endpoint = row["comparison"][side]
            assert endpoint["scope"] == report["resolved"][side]
            for item in endpoint["evidence"]:
                assert item["reference"]["version"] == version
                assert item["reference"]["commit"] == endpoint["scope"]["commit"]
                exported.write_text(json.dumps(item))
                assert (
                    main([*cfg, "verify-citation", _DIST, "--version", version, str(exported)]) == 0
                )
                assert json.loads(capsys.readouterr().out)["citation_status"] == "verified"
    assert sha256(index.read_bytes()).digest() == before


def test_unavailable_version_and_unbuilt_inventory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _, db = _repo(tmp_path, b"def stable(): pass\n")
    _bind(db, repo, commit(repo, "indexed documentation only"), "1")
    assert main(["--db", str(db), "audit", _DIST, "1", "9", "demo.stable"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["resolved"]["from"]["version"] == "1"
    assert report["resolved"]["to"] is None
    assert report["summary"]["breaking_changes"] == 0
    assert report["summary"]["needs_review"] == 1
    item = report["results"][0]
    assert item["status"] == "UNAVAILABLE"
    for side, code in (("from", "API_SNAPSHOT_UNAVAILABLE"), ("to", "VERSION_UNAVAILABLE")):
        endpoint = item["comparison"][side]
        assert endpoint["diagnostics"][0]["code"] == code
        assert endpoint["evidence"] == [] and endpoint["absence_basis"] is None


def test_invalid_source_is_an_operational_failure(
    index: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with connection(index, "rw") as db:
        db.execute("UPDATE api_files SET original = x'00'")
    assert main(["--db", str(index), "audit", _DIST, "1", "2", *_SYMBOLS]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["invalid_symbols"] == len(_SYMBOLS)
    for row in report["results"]:
        assert row["status"] == "INVALID"
        assert row["comparison"]["from"]["evidence"] == []
        assert row["comparison"]["to"]["diagnostics"][0]["code"] == "API_PROVENANCE_INVALID"


@pytest.mark.parametrize(
    "args",
    [
        ["bad/name", "1", "2", "demo.stable"],
        [_DIST, ">=1", "2", "demo.stable"],
        [_DIST, "1", "2.*", "demo.stable"],
        [_DIST, "1", "9" * 129, "demo.stable"],
        [_DIST, "1", "2", "a" * 513],
        [_DIST, "1", "2", "demo._private"],
        [_DIST, "1", "2", "demo.stable", "demo.stable"],
        [_DIST, "1", "2", "demo.stable", "demo.bad()"],
        [_DIST, "1", "2", *(f"demo.f{i}" for i in range(33))],
    ],
)
def test_invalid_input_precedes_index_access(
    args: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "absent.sqlite"
    assert main(["--db", str(missing), "audit", *args]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "audit" in captured.err and not missing.exists()


def test_full_batch_keeps_distinct_versions_for_shared_snapshot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _, path = _repo(tmp_path, b"def stable(): pass\n")
    oid = commit(repo, "shared snapshot")
    for version in ("1", "1.1"):
        _bind(path, repo, oid, version)
    _build(path, repo)
    names = ["demo.stable", *(f"demo.absent{i}" for i in range(31))]
    assert main(["--db", str(path), "audit", _DIST, "1", "1.1", *names]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(report["results"]) == 32
    stable = report["results"][0]
    assert stable["status"] == "UNCHANGED" and not stable["review_reasons"]
    old, new = (stable["comparison"][s]["evidence"][0]["reference"] for s in ("from", "to"))
    assert old["commit"] == new["commit"] == oid
    assert old["version"] == "1" and new["version"] == "1.1"
    assert old["reference_id"] != new["reference_id"]


def test_missing_symbol_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["audit", _DIST, "1", "2"])
    assert error.value.code == 2
    assert not capsys.readouterr().out
