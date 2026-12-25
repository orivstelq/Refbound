"""An installed, offline first query over original demonstration material."""

import os
import subprocess
from dataclasses import asdict
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from typing import Any

from refbound.database import initialize
from refbound.inputs import Limits, RefboundError
from refbound.retrieval import query
from refbound.store import ingest


def first_query() -> dict[str, Any]:
    git_path = which("git", path=os.defpath)
    if git_path is None:
        raise RefboundError("install Git to run the offline demo")
    env = {
        "PATH": os.defpath,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Refbound demo",
        "GIT_COMMITTER_NAME": "Refbound demo",
        "GIT_AUTHOR_EMAIL": "demo@refbound.invalid",
        "GIT_COMMITTER_EMAIL": "demo@refbound.invalid",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
    }
    with TemporaryDirectory(prefix="refbound-demo-") as directory:
        root = Path(directory)
        repo = root / "source"
        repo.mkdir()

        def git(*args: str) -> None:
            try:
                subprocess.run(
                    [git_path, "-c", "core.hooksPath=/dev/null", *args],
                    cwd=repo,
                    env=env,
                    capture_output=True,
                    check=True,
                    timeout=10,
                )
            except (subprocess.SubprocessError, OSError) as error:
                raise RefboundError(f"could not create demo snapshot: git {args[0]}") from error

        git("init", "--template=", "--object-format=sha1", "--initial-branch=main", "--quiet")
        (repo / "timeout.md").write_bytes(
            b"# Request timeout\n\n"
            b"Lantern waits 30 seconds before timing out a request. "
            b"Set `timeout=None` to disable the request timeout.\n"
        )
        git("add", "timeout.md")
        git("commit", "--quiet", "-m", "Lantern 2.0 documentation")
        index = root / "demo.sqlite3"
        initialize(index)
        ingest(index, repo, "refbound-demo/lantern", "refs/heads/main", "lantern", "2.0", Limits())
        result = query(index, "lantern", "waits 30 seconds", pin="2.0", mode="bm25", result_limit=1)
        if result.scope is None or not result.evidence:
            raise RefboundError("demo index did not return verified documentation; run doctor")
        return asdict(result)
