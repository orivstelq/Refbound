"""Export complete passages from an allowlist of redistributable documentation files."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from refbound.database import connection, initialize, transaction
from refbound.inputs import Limits
from refbound.registry import get_release
from refbound.store import citations, ingest, verify_citation

_SOURCES = {
    "httpx": (
        ("0.27.2", "0.28.1"),
        (
            "docs/advanced/authentication.md",
            "docs/advanced/proxies.md",
            "docs/advanced/resource-limits.md",
            "docs/advanced/timeouts.md",
        ),
        "httpx-license.txt",
    ),
    "flask": (
        ("2.3.3", "3.0.3"),
        ("docs/quickstart.rst", "docs/config.rst"),
        "flask-license.txt",
    ),
}


def build(corpus: Path, index: Path) -> dict[str, Any]:
    initialize(index)
    libraries = []
    for package, (pins, paths, license_file) in _SOURCES.items():
        versions = []
        for version in pins:
            library, release = get_release(package, version)
            repo = corpus / f"{package}-{release.tag}"
            binding = ingest(
                index,
                repo,
                library.repository,
                release.commit,
                package,
                version,
                Limits(),
                sources=paths,
            )
            with connection(index) as db, transaction(db):
                rows = db.execute(
                    """SELECT o.id, o.chunk_sha256 FROM occurrences o
                       JOIN source_files f ON f.id = o.file_id WHERE o.snapshot_id = ?
                       ORDER BY f.path, o.start_byte""",
                    (binding.snapshot_id,),
                ).fetchall()
                files: dict[str, dict[str, Any]] = {}
                for rowid, digest in rows:
                    _, (item,) = citations(db, binding, digest, 1, rowid)
                    ref = item.reference
                    assert ref is not None
                    assert verify_citation(index, package, version, ref, item.quote) == item
                    document = files.setdefault(
                        item.source_path,
                        {
                            "path": item.source_path,
                            "source_sha256": item.source_sha256,
                            "passages": [],
                        },
                    )
                    document["passages"].append(
                        {
                            "id": ref.reference_id,
                            "sha256": digest,
                            "quote": item.quote,
                            "heading": " / ".join(heading.title for heading in item.headings),
                            "bytes": [item.start_byte, item.end_byte],
                            "lines": [item.start_line, item.end_line],
                        }
                    )
            versions.append(
                {
                    "version": binding.version,
                    "commit": release.commit,
                    "files": list(files.values()),
                }
            )
        libraries.append(
            {
                "package": package,
                "repository": library.repository,
                "license": library.license,
                "license_file": license_file,
                "versions": versions,
            }
        )
    return {"schema_version": 1, "libraries": libraries}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="refbound-public-corpus-") as work:
        result = build(args.corpus, Path(work) / "browser.sqlite3")
    payload = json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n"
    if len(payload.encode("utf-8")) > 550 * 1024:
        raise ValueError("browser corpus exceeds the 550 KiB asset budget")
    args.output.write_text(payload, encoding="utf-8")
