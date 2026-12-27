import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_m1_store import commit
from test_m4_api import _DIST, _bind, _build, _repo

from refbound.api_store import verify_api_citation
from refbound.call_gate import check_calls
from refbound.cli import main
from refbound.inputs import InputError, RefboundError


@pytest.fixture
def scopes(tmp_path: Path) -> tuple[Path, str, str]:
    repo, module, path = _repo(
        tmp_path,
        b"def send(value, /, *, proxies=None): pass\n"
        b"def fallback(value=3, /, **options): pass\n"
        b"class Client:\n    def __init__(self, *, transport=None): pass\n"
        b"class Options:\n    def __init__(receiver, **options): pass\n"
        b"class Named:\n    def __init__(self, **options): pass\n",
    )
    before = commit(repo, "older scope")
    _bind(path, repo, before, "1")
    _build(path, repo)
    (module / "__init__.py").write_text(
        "def send(value, /): pass\n"
        "def fallback(value=3, /, **options): pass\n"
        "class Client:\n    def __init__(self): pass\n"
        "class Options:\n    def __init__(name, **options): pass\n"
        "class Named:\n    def __init__(self, *, __detail=None): pass\n"
    )
    after = commit(repo, "newer scope")
    _bind(path, repo, after, "2")
    _build(path, repo, "2")
    return path, before, after


def test_direct_bound_shape_and_verified_declaration_citations(
    scopes: tuple[Path, str, str],
) -> None:
    path, before, after = scopes
    source = (
        b"from demo import send, fallback\nimport demo as d\n"
        b"send('data', proxies=None)\nd.Client(transport=object())\n"
        b"fallback(value=8)\nsend('data')\nsend(value='baseline fails')\n"
        b"send(*values)\n"
    )
    report = check_calls(
        path, _DIST, "1.0", "2", "demo", source, old_commit=before, new_commit=after
    )
    assert report.verdict == "breaking"
    assert [item.verdict for item in report.findings] == [
        "breaking",
        "breaking",
        "binds-both",
        "binds-both",
        "baseline-rejects",
        "unknown",
    ]
    assert len(report.declarations) == 3
    for pair in report.declarations:
        for pin, side in (("1", pair.before), ("2", pair.after)):
            assert side.scope is not None and side.scope.commit == (before if pin == "1" else after)
            for citation in side.evidence:
                assert (
                    verify_api_citation(path, _DIST, pin, citation.reference, citation.quote)
                    == citation
                )


def test_missing_scope_and_pins(scopes: tuple[Path, str, str]) -> None:
    path, before, after = scopes
    raw = b"from demo import send\nsend('ok')\n"
    report = check_calls(path, _DIST, "1", "3", "demo", raw)
    assert report.scope_to is None and report.verdict == "inconclusive"
    with pytest.raises(RefboundError, match="supplied commit"):
        check_calls(path, _DIST, "1", "2", "demo", raw, old_commit=after, new_commit=before)
    with pytest.raises(InputError, match="distinct"):
        check_calls(path, _DIST, "1", "1.0", "demo", raw)


def test_cli_keeps_source_private(
    tmp_path: Path, scopes: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    db, _, _ = scopes
    source = tmp_path / "caller.py"
    marker = tmp_path / "executed"
    source.write_text(
        "from demo import send\n"
        f"send(open({str(marker)!r}, 'w'), proxies='sensitive fixture value')\n"
    )
    options = ["--db", str(db), "check-calls", _DIST, "1", "2", "--import-package", "demo"]
    assert main([*options, str(source)]) == 3
    out = capsys.readouterr().out
    assert json.loads(out)["verdict"] == "breaking"
    assert "sensitive fixture value" not in out and not marker.exists()
    source.write_text("from demo import send\nsend('ok')\n")
    assert main([*options, str(source)]) == 0
    source.write_text("from demo import send\nsend(*values)\n")
    assert main([*options, str(source)]) == 4


def test_repository_audit_reports_aliases_breaks_and_skipped_files(
    tmp_path: Path, scopes: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    db, before, after = scopes
    root = tmp_path / "app"
    (root / "lib").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        f'[project]\ndependencies = ["{_DIST}>=1"]\n[dependency-groups]\ntest = ["{_DIST}>=2"]\n'
    )
    (root / "a.py").write_text("import demo as lib\nlib.send(1, proxies=None)\n")
    (root / "lib" / "b.py").write_text("from demo import send as call\ncall(*args)\n")
    (root / "broken.py").write_text("not Python source\n")
    (root / "symlink.py").symlink_to(root / "a.py")
    (root / ".venv").mkdir()
    (root / ".venv/ignored.py").write_text("from demo import send\nsend(1, proxies=None)\n")
    options = [
        "--db",
        str(db),
        "audit-repo",
        _DIST,
        "2",
        str(root),
        "--from-version",
        "1",
        "--import-package",
        "demo",
        "--json",
    ]
    assert main(options) == 3
    report = json.loads(capsys.readouterr().out)
    assert [row["alias"] for row in report["imports"]] == ["lib", "call"]
    assert [(row["path"], row["verdict"], row["call"]["line"]) for row in report["findings"]] == [
        ("a.py", "breaking", 2),
        ("lib/b.py", "unknown", 2),
    ]
    assert [row["path"] for row in report["skipped_files"]] == ["broken.py", "symlink.py"]
    assert len(report["metadata"]["declarations"]) == 2
    declaration = report["declarations"][0]
    assert declaration["before"]["evidence"][0]["reference"]["commit"] == before
    assert declaration["after"]["evidence"][0]["reference"]["commit"] == after
    assert report["structural_changes"][0]["changes"][0]["label"] == "PARAMETER_REMOVED"


def test_constructor_implicit_receiver_is_already_bound(scopes: tuple[Path, str, str]) -> None:
    path, _, _ = scopes
    source = b"from demo import Options\nOptions(name='example')\n"
    report = check_calls(path, _DIST, "1", "2", "demo", source)
    assert report.verdict == "breaking"
    assert report.findings[0].before == "binds" and report.findings[0].after == "rejects"
    assert "multiple values" in report.findings[0].reason


@pytest.mark.parametrize("keyword", [b"__detail", b"_Named__detail"])
def test_constructor_with_mangled_parameter_is_uncertain(
    scopes: tuple[Path, str, str], keyword: bytes
) -> None:
    path, _, _ = scopes
    source = b"from demo import Named\nNamed(" + keyword + b"=42)\n"
    report = check_calls(path, _DIST, "1", "2", "demo", source)
    assert report.verdict == "inconclusive" and report.findings[0].after == "unknown"


def test_method_binding_matches_python_and_preserves_dynamic_uncertainty(tmp_path: Path) -> None:
    # Execute only this original, trusted test fixture to independently
    # compare AST-derived binding with Python's descriptor and call behavior.
    old = """\
class Broker:
    def send(self, batch=1, /, *, buffer=2, **extra): pass
    @classmethod
    def open(cls, address, /, *, retry=2): pass
    @staticmethod
    def join(*parts): pass
    def __call__(self, topic, /): pass

class Factory:
    def __new__(cls): return Broker()
    def send(self): pass

def lookup(key): pass
"""
    new = old.replace("buffer=2, **extra", "size=2").replace("retry=2", "retry")
    new = new.replace("def lookup(key): pass", "lookup = 0")
    repo, module, db = _repo(tmp_path, b"from .broker import Broker, Factory, lookup\n")
    for version, declarations in (("1", old), ("2", new)):
        (module / "broker.py").write_text(declarations)
        oid = commit(repo, version)
        _bind(db, repo, oid, version)
        _build(db, repo, version)

    calls = {
        "B.send(receiver, buffer=7)": "breaking",
        "B.send(buffer=7)": "baseline-rejects",
        "B().send(1, buffer=2)": "breaking",
        "B.open('a')": "breaking",
        "B().open('a', retry=2)": "binds-both",
        "B.join(1, 2)": "binds-both",
        "B().join(1, 2)": "binds-both",
        "B()('topic')": "binds-both",
        "demo.broker.Broker.send(receiver, size=1)": "binds-both",
        "demo.lookup(0)": "breaking",
        "demo.Factory().send()": "unknown",
        "B.send(receiver, **options)": "unknown",
    }
    oracle = []
    for declarations in (old, new):
        namespace: dict[str, object] = {}
        exec(declarations, namespace)
        demo = SimpleNamespace(**namespace)
        demo.broker = demo
        oracle.append({"B": demo.Broker, "demo": demo, "receiver": object()})
    for expression, expected in calls.items():
        source = f"import demo.broker\nfrom demo import Broker as B\n{expression}\n".encode()
        report = check_calls(db, _DIST, "1", "2", "demo", source)
        finding = report.findings[-1]
        assert finding.verdict == expected, expression
        if expected == "unknown":
            continue
        actual = []
        for globals_ in oracle:
            try:
                eval(expression, globals_)
            except TypeError:
                actual.append("rejects")
            else:
                actual.append("binds")
        assert (finding.before, finding.after) == tuple(actual), expression


def test_variadic_binding_can_break_even_when_a_parameter_widens(tmp_path: Path) -> None:
    from refbound.api_compare import compare

    repo, module, db = _repo(
        tmp_path,
        b"def accept(value, /, **options): pass\n"
        b"def tail(*values, mode): pass\n"
        b"def required(name, **options): pass\n"
        b"def optional(name=None, **options): pass\n",
    )
    _bind(db, repo, commit(repo, "initial"), "1")
    _build(db, repo)
    (module / "__init__.py").write_text(
        "def accept(value, **options): pass\n"
        "def tail(mode, *values): pass\n"
        "def required(name, /, **options): pass\n"
        "def optional(name=None, /, **options): pass\n"
    )
    _bind(db, repo, commit(repo, "new conventions"), "2")
    _build(db, repo, "2")
    source = (
        b"import demo\ndemo.accept(1, value=2)\ndemo.tail(1, mode=2)\n"
        b"demo.required(name=2)\ndemo.optional(name=2)\n"
    )
    findings = check_calls(db, _DIST, "1", "2", "demo", source).findings
    assert [f.verdict for f in findings] == ["breaking"] * 3 + ["binds-both"]
    for f in findings:
        assert f.call.symbol
        diff = compare(db, _DIST, "1", "2", f.call.symbol)
        expected = "BREAKING" if f.verdict == "breaking" else "POTENTIALLY_BREAKING"
        assert [(c.label, c.impact) for c in diff.changes] == [("PARAMETER_KIND_CHANGED", expected)]
