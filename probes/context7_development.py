"""Capture the shared exposed development cases from Context7's public API."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from retrieval_diagnosis import EXPOSED

from refbound.registry import LIBRARIES

# Every exposed request on the nine exact pins in the recorded scope
# preflight. These IDs are not a publication acceptance set.
CASES = frozenset(
    ("r01", "r02", "r07", "r09", "r14", "r16", "r25", "r27", "r28", "r31", "r34", "r35")
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = args.manifest.read_bytes()
    if sha256(raw).hexdigest() != EXPOSED:
        parser.error("only the exposed v1.1-eval-1 development manifest is supported")
    libraries = {library.package: library for library in LIBRARIES}
    with args.output.open("x", encoding="utf-8") as stream:
        for row in json.loads(raw)["cases"]:
            if row["id"] not in CASES:
                continue
            library = libraries[row["package"]]
            release = next(item for item in library.releases if item.version == row["version"])
            params = urlencode(
                {
                    "libraryId": f"/{library.repository}@{release.tag}",
                    "query": row["question"],
                    "type": "json",
                }
            )
            started = monotonic()
            try:
                with urlopen(
                    "https://context7.com/api/v2/context?" + params, timeout=30
                ) as response:
                    status, retry = response.status, response.headers.get("Retry-After")
                    raw = response.read(1024 * 1024 + 1)
                    data = (
                        json.loads(raw)
                        if len(raw) <= 1024 * 1024
                        else {"error": "response_too_large"}
                    )
            except HTTPError as error:
                status, retry, data = error.code, error.headers.get("Retry-After"), {}
            except (URLError, TimeoutError) as error:
                status, retry, data = None, None, {"error": type(error).__name__}
            print(
                json.dumps(
                    {
                        "case": row["id"],
                        "status": status,
                        "retry_after": retry,
                        "response": data,
                        "seconds": monotonic() - started,
                    },
                    ensure_ascii=False,
                ),
                file=stream,
                flush=True,
            )
            if status == 429 or retry:
                return


if __name__ == "__main__":
    main()
