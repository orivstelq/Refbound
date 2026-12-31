"""Static API comparison, provenance, and compatibility migration tests."""

import importlib.util
import json
import sqlite3
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from test_m1_store import commit, git, make_repo

import refbound.api_store as api_store
from refbound.api_compare import compare
from refbound.api_store import ApiLimits, build_api, verify_api_citation
from refbound.cli import main
from refbound.database import connection, initialize, schema_version
from refbound.inputs import Limits, RefboundError
from refbound.retrieval import query
from refbound.store import ingest, inspect, verify_citation

_DIST = "fixture-api"


def _repo(tmp: Path, source: bytes) -> tuple[Path, Path, Path]:
    repo = make_repo(tmp / "source")
    (repo / "README.md").write_text("# Notes\n\nCompatibility guidance.\n")
    (repo / "CHANGELOG.md").write_text("# Changes\n\nThe stable function was revised.\n")
    (repo / "pyproject.toml").write_text('[project]\nname = "fixture-api"\n')
    module = repo / "demo"
    module.mkdir()
    (module / "__init__.py").write_bytes(source)
    path = tmp / "db.sqlite"
    initialize(path)
    return repo, module, path


def _bind(path: Path, repo: Path, oid: str, pin: str) -> None:
    ingest(path, repo, "fixture/api", oid, _DIST, pin, Limits())


def _build(path: Path, repo: Path, version: str = "1") -> api_store.BuildResult:
    return build_api(path, _DIST, version, repo, "demo")


def test_labeled_comparison_benchmark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    location = Path(__file__).resolve().parents[1] / "probes" / "m4_api.py"
    spec = importlib.util.spec_from_file_location("refbound_m4_benchmark", location)
    assert spec is not None and spec.loader is not None
    probe = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, probe)
    spec.loader.exec_module(probe)
    repo, path, pins = probe.synthetic(tmp_path)
    results = probe.measure(path, repo, "fixture-api-dist", "fixture_api", pins, probe._SYNTHETIC)
    assert results["correct"] == 27 and results["cases"] == 28
    assert results["false_breaking"] == 1  # The historical rubric is unchanged.
    assert results["missed_breaking"] == results["false_removal"] == 0
    mismatches = results["mismatches"]
    assert isinstance(mismatches, list)
    (changed,) = mismatches
    assert changed["symbol"] == "fixture_api.shape"
    assert changed["actual"] == [("SYMBOL_KIND_CHANGED", "BREAKING")]
    assert results["unknown"] == 2
    assert results["citation_valid"] == results["citations"] > 0
    assert results["exact_version"] == 56
    gone = compare(path, "fixture-api-dist", "1", "2", "fixture_api.disappears")
    assert gone.before.evidence and gone.after.status == "ABSENT"
    assert gone.after.absence_basis and gone.after.evidence == ()
    added = compare(path, "fixture-api-dist", "1", "2", "fixture_api.introduced")
    assert added.before.status == "ABSENT" and added.before.evidence == ()
    assert added.after.evidence
    alias = compare(path, "fixture-api-dist", "1", "2", "fixture_api.reexport")
    assert alias.before.symbol is not None
    assert alias.before.symbol.alias_target == "fixture_api._implementation.reexport"
    assert [c.reference.role for c in alias.before.evidence] == ["definition", "export"]
    private = compare(path, "fixture-api-dist", "1", "2", "fixture_api._private")
    assert private.before.status == private.after.status == "ABSENT"


def test_existing_inventory_can_add_call_protocol_without_changing_citations(
    tmp_path: Path,
) -> None:
    repo, _, db = _repo(tmp_path, b"class Pipeline:\n    def __call__(self, data): pass\n")
    _bind(db, repo, commit(repo, "call protocol"), "1")
    _build(db, repo)
    endpoint = compare(db, _DIST, "1", "2", "demo.Pipeline").before
    with connection(db, "rw") as con:
        for table in ("api_locations", "api_symbols"):
            con.execute(f"DELETE FROM {table} WHERE name = ?", ("demo.Pipeline.__call__",))
        con.execute("UPDATE api_snapshots SET symbols = symbols - 1")
    assert not _build(db, repo).reused
    assert _build(db, repo).reused
    for citation in endpoint.evidence:
        assert verify_api_citation(db, _DIST, "1", citation.reference, citation.quote) == citation
    assert compare(db, _DIST, "1", "2", "demo.Pipeline.__call__").before.status == "PRESENT"


def test_static_only_python_and_exact_crlf_quotes(tmp_path: Path) -> None:
    marker = tmp_path / "code-executed"
    data = (
        "from pathlib import Path\r\n"
        f"Path({str(marker)!r}).touch()\r\n"
        "def decorator(fn):\r\n"
        f"    Path({str(marker)!r}).touch()\r\n"
        "    return fn\r\n"
        f"def stable(label='café', state=Path({str(marker)!r}).touch()):\r\n"
        "    return label\r\n"
        "@decorator\r\n"
        "def guarded():\r\n"
        "    return 1\r\n"
    ).encode()
    repo, _, path = _repo(tmp_path, data)
    _bind(path, repo, commit(repo, "source with side effects"), "1")
    result = _build(path, repo)
    assert result.completeness == "partial" and not marker.exists()
    stable = compare(path, _DIST, "1", "1", "demo.stable").before
    assert stable.status == "PRESENT"
    assert stable.symbol is not None and stable.symbol.parameters is not None
    default = stable.symbol.parameters[1].default
    assert default is not None and "touch()" in default
    citation = stable.evidence[0]
    ref = citation.reference
    assert ref.start_line == 6 and ref.end_line == 7
    assert citation.quote.encode() == data[ref.start_byte : ref.end_byte]
    assert "café" in citation.quote and citation.quote.endswith("\r\n")
    assert verify_api_citation(path, _DIST, "1", ref, citation.quote) == citation
    guarded = compare(path, _DIST, "1", "1", "demo.guarded").before
    assert guarded.status == "PRESENT"
    assert "UNKNOWN_DECORATOR" in {diagnostic.code for diagnostic in guarded.diagnostics}
    assert compare(path, _DIST, "1", "1", "demo.guarded").changes[0].label == "UNKNOWN"
    assert not marker.exists()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("demo.explicit", "PRESENT"),
        ("demo.hidden", "ABSENT"),
        ("demo.alias", "UNKNOWN"),
        ("demo.feature.guarded", "UNKNOWN"),
        ("demo.feature.not_observed", "UNKNOWN"),
        ("demo.unsupported.missing", "UNKNOWN"),
        ("demo.explicit.value", "PRESENT"),
    ],
)
def test_exports_aliases_properties_and_incomplete_scopes(
    tmp_path: Path, name: str, expected: str
) -> None:
    repo, module, path = _repo(
        tmp_path,
        b"from ._missing import alias\nfrom . import feature, unsupported\n"
        b"__all__ = ['explicit', 'alias', 'feature', 'unsupported']\n"
        b"def hidden(): pass\nclass explicit:\n"
        b"    @property\n    def value(self) -> int: return 1\n"
        b"    @value.setter\n    def value(self, value): pass\n",
    )
    (module / "feature.py").write_text(
        "if condition:\n    def guarded(): pass\ndef __getattr__(name): raise ValueError(name)\n"
    )
    (module / "unsupported.py").write_text("def not_python(\n")
    _bind(path, repo, commit(repo, "partial scope"), "1")
    result = _build(path, repo)
    assert result.completeness == "partial"
    finding = compare(path, _DIST, "1", "1", name).before
    assert finding.status == expected
    if name.endswith(".value"):
        assert finding.symbol is not None and finding.symbol.kind == "property"
        assert "@property" in finding.evidence[0].quote


def test_src_namespace_stub_distribution_mapping_and_ambiguous_root(tmp_path: Path) -> None:
    repo, module, path = _repo(tmp_path, b"def old(): pass\n")
    part = repo / "src" / "demo" / "component"
    part.mkdir(parents=True)
    (part / "__init__.pyi").write_text("def typed(value: int) -> str: ...\n")
    oid = commit(repo, "flat package and src namespace")
    _bind(path, repo, oid, "1")
    with pytest.raises(RefboundError, match="no unique"):
        _build(path, repo)
    with pytest.raises(RefboundError, match="source root"):
        build_api(path, _DIST, "1", repo, "demo", source_root="../src")
    result = build_api(path, _DIST, "1", repo, "demo", source_root="src")
    assert result.inventory.source_root == "src"
    side = compare(path, _DIST, "1", "1", "demo.component.typed").before
    assert side.status == "PRESENT"
    assert side.evidence[0].reference.source_path == "src/demo/component/__init__.pyi"
    assert compare(path, _DIST, "1", "1", "demo.old").after.status == "UNKNOWN"
    (repo / "pyproject.toml").write_text('[project]\nname = "some-other-dist"\n')
    _bind(path, repo, commit(repo, "incorrect distribution mapping"), "2")
    with pytest.raises(RefboundError, match="distribution"):
        build_api(path, _DIST, "2", repo, "demo", source_root="src")
    assert module.exists()


def test_shared_commit_keeps_version_bound_citations_and_stable_output(tmp_path: Path) -> None:
    repo, _, path = _repo(tmp_path, b"def stable(value: int = 3): return value\n")
    oid = commit(repo, "only commit")
    other = tmp_path / "reverse.sqlite"
    initialize(other)
    for db, order in ((path, ("1", "1.1")), (other, ("1.1", "1"))):
        for version in order:
            _bind(db, repo, oid, version)
        assert not _build(db, repo, order[0]).reused
        assert _build(db, repo, order[1]).reused
    result = compare(path, _DIST, "1", "1.1", "demo.stable")
    assert result == compare(other, _DIST, "1", "1.1", "demo.stable")
    assert result.before.scope is not None and result.after.scope is not None
    assert result.before.scope.commit == result.after.scope.commit == oid
    assert result.before.scope.version != result.after.scope.version
    old, new = result.before.evidence[0], result.after.evidence[0]
    assert old.quote == new.quote and old.reference.reference_id != new.reference.reference_id
    with pytest.raises(RefboundError, match="exact version"):
        verify_api_citation(path, _DIST, "1.1", old.reference, old.quote)
    with pytest.raises(RefboundError, match="verbatim quote"):
        verify_api_citation(path, _DIST, "1", old.reference, old.quote + " ")
    forged = replace(old.reference, start_byte=1)
    with pytest.raises(RefboundError, match="differs from verified source"):
        verify_api_citation(
            path, _DIST, "1", replace(forged, reference_id=forged.fingerprint()), ""
        )
    result = compare(path, _DIST, "9", "1.1", "demo.stable")
    assert result.before.status == "UNAVAILABLE" and result.before.evidence == ()
    assert result.after.status == "PRESENT"


@pytest.mark.parametrize("unsafe", ["symlink", "gitlink"])
def test_api_reader_rejects_selected_symlinks_and_submodules(tmp_path: Path, unsafe: str) -> None:
    repo, module, path = _repo(tmp_path, b"def stable(): pass\n")
    old = commit(repo, "safe")
    _bind(path, repo, old, "1")
    if unsafe == "symlink":
        (module / "foreign.py").symlink_to("/etc/passwd")
        oid = commit(repo, "symlink")
    else:
        git(repo, "update-index", "--add", "--cacheinfo", f"160000,{old},demo/foreign")
        git(repo, "commit", "-qm", "gitlink")
        oid = git(repo, "rev-parse", "HEAD")
    # Bind through the safe commit, then simulate a preexisting version carrying the unsafe object.
    with connection(path, "rw") as db:
        db.execute("UPDATE snapshots SET commit_oid = ?", (oid,))
    with pytest.raises(RefboundError, match="unsupported Git tree entry"):
        _build(path, repo)
    with connection(path) as db:
        assert schema_version(db) == 1


def test_worker_timeout_and_input_bound_leave_schema_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _, path = _repo(tmp_path, b"def stable(): pass\n")
    _bind(path, repo, commit(repo, "safe"), "1")
    with pytest.raises(RefboundError, match="file limit"):
        build_api(path, _DIST, "1", repo, "demo", limits=Limits(files=1))

    def timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired("isolated worker", 1)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(RefboundError, match="time limit"):
        build_api(path, _DIST, "1", repo, "demo", settings=ApiLimits(analysis_seconds=1))
    with connection(path) as db:
        assert schema_version(db) == 1


def test_build_reads_only_the_indexed_commit_and_verifies_origin(tmp_path: Path) -> None:
    repo, module, path = _repo(tmp_path, b"def stable(): return 1\n")
    oid = commit(repo, "indexed version")
    _bind(path, repo, oid, "1")
    (module / "__init__.py").write_text("def newer(): return 2\n")
    commit(repo, "unindexed version")
    (module / "__init__.py").write_text("def dirty(): return 3\n")
    with pytest.raises(RefboundError, match="repository disagrees"):
        build_api(path, _DIST, "1", repo, "demo", repository="another/source")
    other = make_repo(tmp_path / "other")
    (other / "demo.py").write_text("def impostor(): pass\n")
    commit(other, "unrelated commit")
    with pytest.raises(RefboundError, match="Git rev-parse"):
        _build(path, other)
    assert _build(path, repo).scope.commit == oid
    assert compare(path, _DIST, "1", "1", "demo.stable").before.status == "PRESENT"
    for name in ("demo.newer", "demo.dirty", "demo.impostor"):
        assert compare(path, _DIST, "1", "1", name).before.status == "ABSENT"
    assert (module / "__init__.py").read_text() == "def dirty(): return 3\n"


def test_external_wildcard_and_runtime_exports_do_not_prove_removal(tmp_path: Path) -> None:
    repo, module, path = _repo(tmp_path, b"def stable(): pass\n")
    _bind(path, repo, commit(repo, "declared export"), "1")
    (module / "__init__.py").write_text("from external_dependency import *\n")
    _bind(path, repo, commit(repo, "external wildcard"), "2")
    (module / "__init__.py").write_text("namespace = globals()\nnamespace['stable'] = factory()\n")
    _bind(path, repo, commit(repo, "runtime namespace"), "3")
    for version in ("1", "2", "3"):
        _build(path, repo, version)
    for version, code in (("2", "UNRESOLVED_WILDCARD"), ("3", "DYNAMIC_NAMESPACE")):
        result = compare(path, _DIST, "1", version, "demo.stable")
        assert result.before.status == "PRESENT" and result.after.status == "UNKNOWN"
        assert result.changes[0].label == "UNKNOWN"
        assert code in {d.code for d in result.after.diagnostics}


def test_migration_rollback_existing_retrieval_and_corrupt_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _, path = _repo(tmp_path, b"def stable(): pass\n")
    _bind(path, repo, commit(repo, "safe"), "1")
    before = query(path, _DIST, "compatibility guidance", pin="1", mode="bm25")
    citation = before.evidence[0].occurrences[0]
    assert citation.reference is not None

    def fail(db: sqlite3.Connection, *args: object) -> None:
        with connection(path) as reader:
            assert schema_version(reader) == 1
        assert schema_version(db) == 2
        raise RefboundError("injected publication failure")

    with monkeypatch.context() as patch:
        patch.setattr(api_store, "_publish", fail)
        with pytest.raises(RefboundError, match="injected"):
            _build(path, repo)
    with connection(path) as db:
        assert schema_version(db) == 1
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name = 'api_files'").fetchone() is None
    assert compare(path, _DIST, "1", "1", "demo.stable").before.status == "UNAVAILABLE"
    assert _build(path, repo).schema_version == 2
    with connection(path) as db:
        indexed = inspect(db)
    assert indexed.api_snapshots and indexed.api_snapshots[0].completeness == "complete"
    after = query(path, _DIST, "compatibility guidance", pin="1", mode="bm25")
    assert after == replace(before, schema_version=2, database_schema_version=2)
    assert verify_citation(path, _DIST, "1", citation.reference, citation.quote) == citation
    with connection(path, "rw") as db:
        db.execute(
            "UPDATE api_locations SET start_byte = start_byte + 1 WHERE name = 'demo.stable'"
        )
    span_error = compare(path, _DIST, "1", "1", "demo.stable")
    assert span_error.before.diagnostics[0].code == "API_PROVENANCE_INVALID"
    with connection(path, "rw") as db:
        db.execute(
            "UPDATE api_locations SET start_byte = start_byte - 1 WHERE name = 'demo.stable'"
        )
        db.execute("UPDATE api_files SET original = ?", (b"def fake(): pass\n",))
    failed = compare(path, _DIST, "1", "1", "demo.stable")
    assert failed.before.diagnostics[0].code == "API_PROVENANCE_INVALID"
    assert failed.before.evidence == () and failed.changes[0].label == "UNKNOWN"


def test_cli_build_compare_citation_migration_docs_and_fresh_api_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fresh = tmp_path / "fresh.sqlite"
    assert main(["--db", str(fresh), "init", "--api"]) == 0
    capsys.readouterr()
    with connection(fresh) as db:
        assert schema_version(db) == 2
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    repo, _, path = _repo(tmp_path, b"def stable(): pass\n")
    _bind(path, repo, commit(repo, "safe"), "1")
    args = ["--db", str(path)]
    assert (
        main(
            [
                *args,
                "build-api",
                _DIST,
                "--version",
                "1",
                "--repo",
                str(repo),
                "--import-package",
                "demo",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["schema_version"] == 2
    assert main([*args, "compare", _DIST, "1", "1", "demo.stable", "--migration-docs"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["from"]["scope"] == output["to"]["scope"]
    assert output["changes"][0]["label"] == "UNCHANGED"
    assert output["migration_documentation"][1]["references"]
    citation = compare(path, _DIST, "1", "1", "demo.stable").before.evidence[0]
    reference = tmp_path / "citation.json"
    reference.write_text(json.dumps(asdict(citation)))
    assert main([*args, "verify-citation", _DIST, "--version", "1", str(reference)]) == 0
    assert json.loads(capsys.readouterr().out)["citation_status"] == "verified"


def test_single_declaration_from_managed_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from refbound import registry, workspace
    from refbound.api_compare import declaration
    from refbound.api_store import ApiReference

    repo, module, _ = _repo(tmp_path, b"def send(name, *, timeout=3, **extra): pass\n")
    monkeypatch.setenv("REFBOUND_HOME", str(tmp_path))
    path = workspace.database()
    initialize(path)
    releases = []
    for pin in ("1", "2"):
        if pin == "2":
            (module / "__init__.py").write_text("def send(name, *, timeout=10, **extra): pass\n")
        rev = commit(repo, pin)
        _bind(path, repo, rev, pin)
        _build(path, repo, pin)
        releases.append(registry.Release(pin, pin, rev, ("README.md",), "LICENSE", "send"))
    library = registry.Library(_DIST, "fixture/api", "fixture", tuple(releases), "", "demo")
    monkeypatch.setattr(registry, "CATALOGUE", (library,))
    workspace.select(_DIST + "@1")
    args = ["api", "demo.send", "--parameter", "timeout"]
    assert main(args + ["--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["status"] == "DECLARED" and answer["declaration"]["default"] == "3"
    for item in answer["endpoint"]["evidence"]:
        ref = ApiReference(**item["reference"])
        assert ref.commit == releases[0].commit
        verify_api_citation(path, _DIST, "1", ref, item["quote"])
    assert answer["endpoint"]["evidence"]
    assert main([*args, "--pin", _DIST + "@2"]) == 0
    assert "default expression = 10" in capsys.readouterr().out
    assert main(["api", "demo.send", "--parameter", "other", "--json"]) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_DECLARED"
    assert main(["api", "demo.send", "--parameter", "name"]) == 0
    assert "required" in capsys.readouterr().out
    assert main(["api", "external.send", "--json"]) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "UNKNOWN"
    assert main([*args, "--pin", ""]) == 2
    binding = workspace.require(_DIST + "@1")
    with pytest.raises(RefboundError, match="snapshot changed"):
        declaration(path, replace(binding, commit=releases[1].commit), "demo.send")
