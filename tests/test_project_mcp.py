import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from refbound.database import initialize
from refbound.inputs import InputError
from refbound.mcp_server import _validate
from refbound.project import preview
from refbound.project_pins import project_pins, resolve_project_pin

_LOCK = (
    'version=1\nrequires-python=">=3.12"\n'
    '[[package]]\nname="demo"\nversion="1.0"\nsource={virtual="."}\n'
    'dependencies=[{name="httpx"}]\n'
)
_ENTRY = '[[package]]\nname="httpx"\nversion="{}"\nsource={{registry="https://pypi.org/simple"}}\n'


@pytest.mark.parametrize(
    ("spec", "versions", "status"),
    [
        ("==0.28.1", [], "PINNED"),
        (">=0.28", ["0.28.1"], "PINNED"),
        (">=0.28", [], "PIN_MISSING"),
        ("==0.28.1", ["0.27.2"], "PIN_CONFLICT"),
        ("==0.28.1", ["0.28.1", "0.27.2"], "PIN_CONFLICT"),
        ("!=0.28.1", ["0.28.1"], "PIN_CONFLICT"),
        ("==0.28.1; python_version > '3.9'", ["0.28.1"], "PIN_CONDITIONAL"),
        ("==0.99.2", [], "VERSION_UNAVAILABLE"),
    ],
)
def test_pins(tmp_path: Path, spec: str, versions: list[str], status: str) -> None:
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\ndependencies=["httpx{spec}","private-name"]'
    )
    if versions:
        (tmp_path / "uv.lock").write_text(_LOCK + "".join(_ENTRY.format(v) for v in versions))
    data = project_pins(tmp_path)
    assert list(data["dependencies"]) == ["httpx"]
    assert data["dependencies"]["httpx"]["status"] == status
    if status == "PINNED":
        db = tmp_path / "absent.db"
        assert resolve_project_pin(tmp_path, "httpx", db)["status"] == "INDEX_UNAVAILABLE"
        assert not db.exists()
        initialize(db)
        assert resolve_project_pin(tmp_path, "httpx", db)["status"] == "VERSION_UNAVAILABLE"


def test_metadata_files_and_paths(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    manifest = root / "pyproject.toml"
    manifest.write_text("[broken")
    assert project_pins(root)["status"] == "INVALID_PROJECT_METADATA"
    manifest.write_text("")
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    assert project_pins(alias)["status"] == "INVALID_PROJECT_METADATA"
    lock = root / "uv.lock"
    lock.write_text("version=2")
    assert project_pins(root)["status"] == "INVALID_PROJECT_METADATA"
    lock.unlink()
    lock.symlink_to(manifest)
    assert project_pins(root)["status"] == "INVALID_PROJECT_METADATA"
    assert preview("codex", root)["preview"].endswith("--project-root " + str(root))


def test_compound_inputs() -> None:
    a = {"package": "httpx", "query": "x"}
    with pytest.raises(InputError):
        _validate("search_documentation", a)
    _validate("search_documentation", a, project=True)
    for extra in (
        {"root": "."},
        {"subqueries": ["a", "b", "c"]},
        {"subqueries": [" "]},
        {"subqueries": ["é" * 2049]},
        {"detail": "raw"},
    ):
        with pytest.raises(InputError):
            _validate("search_documentation", {**a, **extra}, project=True)


def test_readonly_resource(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies=["httpx==0.28.1"]')

    async def run() -> None:
        cmd = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "refbound",
                "--db",
                str(tmp_path / "db"),
                "mcp",
                "--project-root",
                str(tmp_path),
                "--lexical-default",
            ],
        )
        async with Client(cmd) as c:
            resources = (await c.list_resources()).resources
            assert len(resources) == 1
            res = await c.read_resource(resources[0].uri)
            assert "PINNED" in res.model_dump_json()
            schema = next(
                t for t in (await c.list_tools()).tools if t.name == "search_documentation"
            )
            assert "version" not in schema.input_schema["required"]
            r = await c.call_tool("search_documentation", {"package": "pytest", "query": "patch"})
            assert r.is_error and "PIN_MISSING" in json.dumps(r.structured_content)

    asyncio.run(run())


def test_graph_rejects_detached_nodes_and_conditional_edges(tmp_path: Path) -> None:
    lock = tmp_path / "uv.lock"
    row = _ENTRY.format("0.28.1")
    lock.write_text(_LOCK.replace('dependencies=[{name="httpx"}]', "dependencies=[]") + row)
    assert project_pins(tmp_path)["dependencies"]["httpx"]["status"] == "LOCKFILE_TARGET_MISSING"
    lock.write_text(
        _LOCK.replace('name="httpx"', 'name="httpx", marker="sys_platform == \'darwin\'"') + row
    )
    assert project_pins(tmp_path)["dependencies"]["httpx"]["status"] == "PIN_CONDITIONAL"
    lock.write_text("version=1\n" + row)
    assert project_pins(tmp_path)["status"] == "INVALID_PROJECT_METADATA"


def test_source_override(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies=["httpx==0.28.1"]\n[tool.uv.sources]\nhttpx={path="../fork"}'
    )
    assert project_pins(tmp_path)["dependencies"]["httpx"]["status"] == "PIN_CONDITIONAL"
