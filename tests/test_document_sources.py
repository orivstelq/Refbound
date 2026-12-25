from pathlib import Path

import pytest
from test_m1_store import commit, git

from refbound.database import initialize
from refbound.inputs import Limits, RefboundError
from refbound.retrieval import query
from refbound.store import ingest, verify_citation


def test_scoped_rst_uses_verbatim_bytes_and_does_not_follow_directives(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main")
    raw = (
        b"Title\r\n=====\r\n\r\n.. include:: ../other.rst\r\n\r\n"
        b"   never read\r\n\r\nWelkin lookup.\r\n"
    )
    (repo / "guide.rst").write_bytes(raw)
    (repo / "other.rst").write_bytes(b"SecretQuokka\n")
    (repo / "link.md").symlink_to("other.rst")
    oid = commit(repo, "rst and link")
    index = tmp_path / "test.sqlite3"
    initialize(index)
    with pytest.raises(RefboundError, match="no supported regular documentation"):
        ingest(index, repo, "test/docs", oid, "sample", "1", Limits(), sources=("link.md",))
    ingest(index, repo, "test/docs", oid, "sample", "1", Limits(), sources=("guide.rst",))
    result = query(index, "sample", "Welkin", pin="1", mode="bm25")
    item = result.evidence[0].occurrences[0]
    assert item.headings[0].title == "Title"
    assert item.reference is not None
    assert raw[item.start_byte : item.end_byte] == item.quote.encode()
    assert verify_citation(index, "sample", "1", item.reference, item.quote) == item
    assert not query(index, "sample", "SecretQuokka", pin="1", mode="bm25").evidence
    assert not query(index, "sample", "Welkin", pin="2", mode="bm25").evidence
    with pytest.raises(RefboundError, match="different documentation paths"):
        ingest(index, repo, "test/docs", oid, "sample", "1", Limits(), sources=("other.rst",))
