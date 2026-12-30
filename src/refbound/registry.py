"""Curated, exact local corpus entries. No remote source is executed."""

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from refbound.database import initialize
from refbound.inputs import InputError, Limits, exact_version
from refbound.store import Binding, ingest


@dataclass(frozen=True)
class Release:
    version: str
    tag: str
    commit: str
    paths: tuple[str, ...]
    license_path: str
    smoke_query: str


@dataclass(frozen=True)
class Library:
    package: str
    repository: str
    license: str
    releases: tuple[Release, ...]
    exclusions: str
    api_import: str | None = None
    api_symbol: str | None = None


LIBRARIES = (
    Library(
        "httpx",
        "encode/httpx",
        "BSD-3-Clause",
        (
            Release(
                "0.27.2",
                "0.27.2",
                "609df7ecc0f7cb10a1c998aa9c269bba77337c5f",
                ("docs/", "CHANGELOG.md"),
                "LICENSE.md",
                "request timeout",
            ),
            Release(
                "0.28.1",
                "0.28.1",
                "26d48e0634e6ee9cdc0533996db289ce4b430177",
                ("docs/", "CHANGELOG.md"),
                "LICENSE.md",
                "request timeout",
            ),
        ),
        "Source Markdown, without rendered examples or linked assets.",
        "httpx",
        "httpx.Client",
    ),
    Library(
        "fastapi",
        "fastapi/fastapi",
        "MIT",
        (
            Release(
                "0.99.1",
                "0.99.1",
                "dd4e78ca7b09abdf0d4646fe4697316c021a8b2e",
                ("docs/en/docs/tutorial/",),
                "LICENSE",
                "query parameters",
            ),
            Release(
                "0.100.0",
                "0.100.0",
                "f8356d9fffcc728062cc4dbfc905882969bd5123",
                ("docs/en/docs/tutorial/",),
                "LICENSE",
                "query parameters",
            ),
        ),
        "English tutorial only; injected examples and OpenAPI output are excluded.",
        "fastapi",
        "fastapi.FastAPI",
    ),
    Library(
        "pydantic",
        "pydantic/pydantic",
        "MIT",
        (
            Release(
                "1.10.15",
                "v1.10.15",
                "5476a758c8ac59887dbfa3aa1c3481d0a0e20837",
                ("docs/usage/",),
                "LICENSE",
                "field validation",
            ),
            Release(
                "2.7.4",
                "v2.7.4",
                "1ab655a54c0defdc5a2a9b13bc90feb6fba78719",
                ("docs/concepts/", "docs/migration.md"),
                "LICENSE",
                "field validation",
            ),
        ),
        "Selected guides and migration notes; generated or native API references excluded.",
    ),
    Library(
        "requests",
        "psf/requests",
        "Apache-2.0",
        (
            Release(
                "2.31.0",
                "v2.31.0",
                "147c8511ddbfa5e8f71bbf5c18ede0c4ceb3bba4",
                ("docs/user/", "HISTORY.md"),
                "LICENSE",
                "request timeout",
            ),
            Release(
                "2.32.3",
                "v2.32.3",
                "0e322af87745eff34caffe4df68456ebc20d9068",
                ("docs/user/", "HISTORY.md"),
                "LICENSE",
                "request timeout",
            ),
        ),
        "User guide and history; generated API and linked fixture trees excluded.",
    ),
    Library(
        "flask",
        "pallets/flask",
        "BSD-3-Clause",
        (
            Release(
                "2.3.3",
                "2.3.3",
                "3205b53c7cf69d17fee49cac6b84978175b7dd73",
                ("docs/quickstart.rst", "docs/config.rst", "CHANGES.rst"),
                "LICENSE.rst",
                "routing",
            ),
            Release(
                "3.0.3",
                "3.0.3",
                "c12a5d874c5a014495eb2db8a73f40037bc813ac",
                ("docs/quickstart.rst", "docs/config.rst", "CHANGES.rst"),
                "LICENSE.txt",
                "routing",
            ),
        ),
        "Selected guides and changes only; extension behavior excluded.",
        "flask",
        "flask.Flask",
    ),
    Library(
        "click",
        "pallets/click",
        "BSD-3-Clause",
        (
            Release(
                "8.1.7",
                "8.1.7",
                "874ca2bc1c30d93a4ac6e36a15ed685eafe89097",
                ("docs/", "CHANGES.rst"),
                "LICENSE.rst",
                "command options",
            ),
            Release(
                "8.2.1",
                "8.2.1",
                "fd183b2ced1cb5857784fe7fb22f4982f671f098",
                ("docs/", "CHANGES.rst"),
                "LICENSE.txt",
                "command options",
            ),
        ),
        "Static documentation sources; extension and dynamic callback behavior excluded.",
        "click",
        "click.Context",
    ),
    Library(
        "rich",
        "textualize/rich",
        "MIT",
        (
            Release(
                "13.7.1",
                "v13.7.1",
                "7f580bdcf07a3b269a0e786b6a3aa9c804f393cf",
                ("docs/source/", "CHANGELOG.md"),
                "LICENSE",
                "console markup",
            ),
            Release(
                "13.9.4",
                "v13.9.4",
                "43d3b04725ab9731727fb1126e35980c62f32377",
                ("docs/source/", "CHANGELOG.md"),
                "LICENSE",
                "console markup",
            ),
        ),
        "Documentation and changelog; API inventories exceed the current citation-size limit.",
    ),
    Library(
        "pytest",
        "pytest-dev/pytest",
        "MIT",
        (
            Release(
                "8.1.1",
                "8.1.1",
                "81653ee385f4c62ee7e64502a7b7530096553115",
                ("doc/en/how-to/", "doc/en/deprecations.rst"),
                "LICENSE",
                "fixture scope",
            ),
            Release(
                "8.3.5",
                "8.3.5",
                "b55ab2aabb68c0ce94c3903139b062d0c2790152",
                ("doc/en/how-to/", "doc/en/deprecations.rst"),
                "LICENSE",
                "fixture scope",
            ),
        ),
        "How-to guides and deprecations; generated API and cross-package re-exports excluded.",
    ),
    Library(
        "openai",
        "openai/openai-python",
        "Apache-2.0",
        (
            Release(
                "0.28.1",
                "v0.28.1",
                "f7ccce126325ea35b6e5224ab954652c97a74896",
                ("README.md",),
                "LICENSE",
                "chat completion",
            ),
            Release(
                "1.0.0",
                "v1.0.0",
                "08b8179a6b3e46ca8eb117f819cc6563ae74e27d",
                ("README.md", "api.md"),
                "LICENSE",
                "chat completion",
            ),
        ),
        "Repository usage documents only; service, model and runtime behavior excluded.",
    ),
    Library(
        "django",
        "django/django",
        "BSD-3-Clause",
        (
            Release(
                "4.2.16",
                "4.2.16",
                "6f9fea33137fee6416ff43b775aa9567440a23d3",
                ("docs/topics/db/queries.txt", "docs/releases/4.2.txt"),
                "LICENSE",
                "queryset filtering",
            ),
            Release(
                "5.1.2",
                "5.1.2",
                "c499184f198df8deb8b5f7282b679babef8384ff",
                ("docs/topics/db/queries.txt", "docs/releases/5.1.txt"),
                "LICENSE",
                "queryset filtering",
            ),
        ),
        "ORM queries and series release notes only; no Django application is loaded.",
    ),
    Library(
        "sqlalchemy",
        "sqlalchemy/sqlalchemy",
        "MIT",
        (
            Release(
                "1.4.54",
                "rel_1_4_54",
                "dfe401fd471323638ad3e1b1027d89e01fcbeef5",
                ("doc/build/changelog/migration_20.rst", "doc/build/core/connections.rst"),
                "LICENSE",
                "connection execute",
            ),
            Release(
                "2.0.36",
                "rel_2_0_36",
                "66e31814644bad95c8cda853f03088f59be0053d",
                ("doc/build/changelog/migration_20.rst", "doc/build/core/connections.rst"),
                "LICENSE",
                "connection execute",
            ),
        ),
        "Migration and connection guides only; Sphinx output and extensions excluded.",
    ),
    Library(
        "numpy",
        "numpy/numpy",
        "BSD-3-Clause",
        (
            Release(
                "1.26.4",
                "v1.26.4",
                "9815c16f449e12915ef35a8255329ba26dacd5c0",
                ("doc/source/user/basics.broadcasting.rst",),
                "LICENSE.txt",
                "broadcasting arrays",
            ),
            Release(
                "2.0.2",
                "v2.0.2",
                "854252ded83e6b9c21c4ee80558d354d8a72484c",
                (
                    "doc/source/user/basics.broadcasting.rst",
                    "doc/source/numpy_2_0_migration_guide.rst",
                ),
                "LICENSE.txt",
                "broadcasting arrays",
            ),
        ),
        "Broadcasting and 2.0 migration guides; generated and native declarations excluded.",
    ),
    Library(
        "pandas",
        "pandas-dev/pandas",
        "BSD-3-Clause",
        (
            Release(
                "1.5.3",
                "v1.5.3",
                "2e218d10984e9919f0296931d92ea851c6a6faf5",
                ("doc/source/user_guide/merging.rst", "doc/source/user_guide/indexing.rst"),
                "LICENSE",
                "merge join",
            ),
            Release(
                "2.0.3",
                "v2.0.3",
                "0f437949513225922d851e9581723d82120684a6",
                (
                    "doc/source/user_guide/merging.rst",
                    "doc/source/user_guide/indexing.rst",
                    "doc/source/whatsnew/v2.0.0.rst",
                ),
                "LICENSE",
                "merge join",
            ),
        ),
        "Merge, indexing and release guides; native declarations and generated examples excluded.",
    ),
    Library(
        "scikit-learn",
        "scikit-learn/scikit-learn",
        "BSD-3-Clause",
        (
            Release(
                "1.4.2",
                "1.4.2",
                "8721245511de2f225ff5f9aa5f5fadce663cd4a3",
                ("doc/modules/linear_model.rst", "doc/whats_new/v1.4.rst"),
                "COPYING",
                "linear regression",
            ),
            Release(
                "1.5.2",
                "1.5.2",
                "156ef141f3b270edb06c8ae9af37c55253c0aabe",
                ("doc/modules/linear_model.rst", "doc/whats_new/v1.5.rst"),
                "COPYING",
                "linear regression",
            ),
        ),
        "Linear model guide and series notes; generated and native API declarations excluded.",
    ),
    Library(
        "langchain",
        "langchain-ai/langchain",
        "MIT",
        (
            Release(
                "0.1.20",
                "langchain==0.1.20",
                "5c07a96de1f594c6748ab81ae03c3e7fa88d2b71",
                ("libs/langchain/README.md",),
                "libs/langchain/LICENSE",
                "chains",
            ),
            Release(
                "0.2.17",
                "langchain==0.2.17",
                "76e1dc7e5342f4b993815f1726523272b5c10926",
                ("libs/langchain/README.md", "docs/docs/versions/v0_2/index.mdx"),
                "libs/langchain/LICENSE",
                "chains",
            ),
        ),
        "Core README and migration text; notebooks, JSX rendering and integrations excluded.",
    ),
)


# Preserve the original evaluation pairs. These additional pins were selected
# from the comparator's advertised versions, before relevance scoring.
_EXTRA = {
    "requests": ("2.32.0", "v2.32.0", "d6ebc4a2f1f68b7e355fb7e4dd5ffc0845547f9f"),
    "pytest": ("8.3.4", "8.3.4", "53f8b4e634c5066c4f797a87b20060edbb086240"),
    "flask": ("3.0.0", "3.0.0", "735a4701d6d5e848241e7d7535db898efb62d400"),
}


def _expanded(library: Library) -> Library:
    if library.package not in _EXTRA:
        return library
    version, tag, commit = _EXTRA[library.package]
    extra = replace(library.releases[0], version=version, tag=tag, commit=commit)
    return replace(library, releases=(*library.releases, extra))


CATALOGUE = tuple(map(_expanded, LIBRARIES))


def catalogue(package: str | None = None) -> dict[str, Any]:
    canonical = exact_version(package, "0").package if package is not None else None
    return {
        "response_schema_version": 1,
        "libraries": [
            {
                **asdict(library),
                "indexing_status": "source-and-lexical-citation-smoke-verified",
                "capabilities": (
                    ["lexical-search", "citation-replay", "partial-static-api", "direct-call-check"]
                    if library.api_import is not None
                    else ["lexical-search", "citation-replay"]
                ),
            }
            for library in CATALOGUE
            if canonical in (None, library.package)
        ],
    }


def get_release(package: str, version: str) -> tuple[Library, Release]:
    pin = exact_version(package, version)
    for library in CATALOGUE:
        if library.package == pin.package:
            for release in library.releases:
                if exact_version(package, release.version).version_key == pin.version_key:
                    return library, release
            break
    raise InputError(f"no curated snapshot for {pin.package} {pin.version}; run refbound libraries")


def add_snapshot(
    index: Path, repo: Path, library: Library, release: Release, limits: Limits
) -> Binding:
    if not index.exists():
        initialize(index)
    return ingest(
        index,
        repo,
        library.repository,
        release.commit,
        library.package,
        release.version,
        limits,
        sources=release.paths,
    )
