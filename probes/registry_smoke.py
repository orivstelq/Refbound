"""Verify curated release pins, license notices, source search and declared API coverage."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Any

from refbound.api_compare import compare
from refbound.api_store import build_api
from refbound.application import verify_index
from refbound.call_gate import check_calls
from refbound.database import connection
from refbound.git_source import read_snapshot
from refbound.inputs import Limits, RefboundError
from refbound.registry import LIBRARIES, Library, add_snapshot
from refbound.retrieval import query
from refbound.store import inspect


def smoke(library: Library, corpus: Path, work: Path) -> list[dict[str, Any]]:
    index = work / f"{library.package}.sqlite3"
    results: list[dict[str, Any]] = []
    for release in library.releases:
        slug = library.repository.rsplit("/", 1)[1]
        directory = release.tag if library.package == "langchain" else f"{slug}-{release.tag}"
        repo = corpus / directory
        start = monotonic()
        binding = add_snapshot(index, repo, library, release, Limits())
        build_seconds = monotonic() - start
        assert binding.commit == release.commit
        license_data = (
            read_snapshot(
                repo, release.commit, Limits(), lambda _: {release.license_path}, skip_links=True
            )
            .blobs[0]
            .raw
        )
        assert b"copyright" in license_data.lower() and len(license_data) > 500, (
            release.license_path
        )
        response = query(
            index,
            library.package,
            release.smoke_query,
            pin=release.version,
            mode="bm25",
            result_limit=3,
        )
        assert response.evidence and response.scope is not None, response.diagnostics
        assert response.scope.commit == release.commit
        citations = [item for row in response.evidence for item in row.occurrences]
        for citation in citations:
            assert citation.reference is not None
            verified = verify_index(
                index, library.package, release.version, citation.reference, citation.quote
            )
            assert verified["citation_status"] == "verified"
        with connection(index) as db:
            stats = next(row for row in inspect(db).snapshots if row.commit == release.commit)
        result: dict[str, Any] = {
            "package": library.package,
            "version": release.version,
            "commit": release.commit,
            "license_sha256": sha256(license_data).hexdigest(),
            "files": stats.files,
            "occurrences": stats.occurrences,
            "citations": len(citations),
            "index_seconds": round(build_seconds, 3),
        }
        if library.api_import is not None:
            start = monotonic()
            api = build_api(index, library.package, release.version, repo, library.api_import)
            result.update(
                api_seconds=round(monotonic() - start, 3),
                api_symbols=api.inventory.symbols,
                api_completeness=api.completeness,
            )
        results.append(result)
    if library.api_import is not None and library.api_symbol is not None:
        old, new = library.releases
        comparison = compare(index, library.package, old.version, new.version, library.api_symbol)
        assert comparison.before.status == comparison.after.status == "PRESENT", (
            comparison.before.status,
            comparison.after.status,
        )
        for endpoint in (comparison.before, comparison.after):
            assert endpoint.evidence
            for declaration in endpoint.evidence:
                result = verify_index(
                    index,
                    library.package,
                    endpoint.requested_version,
                    declaration.reference,
                    declaration.quote,
                )
                assert result["citation_status"] == "verified"
        code = f"import {library.api_import}\n{library.api_symbol}()\n".encode()
        checked = check_calls(
            index, library.package, old.version, new.version, library.api_import, code
        )
        assert checked.findings[0].call.symbol == library.api_symbol
        results[-1]["call_check"] = checked.findings[0].verdict
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("packages", nargs="*")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    failed = False
    for library in LIBRARIES:
        if not args.packages or library.package in args.packages:
            try:
                for row in smoke(library, args.corpus, args.work):
                    print(json.dumps(row), flush=True)
            except (RefboundError, AssertionError) as error:
                print(json.dumps({"package": library.package, "error": str(error)}), flush=True)
                failed = True
    raise SystemExit(int(failed))
