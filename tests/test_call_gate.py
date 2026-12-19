import json
from pathlib import Path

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
