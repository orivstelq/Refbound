"""Historical lexical ranks and bounds from the normal exact-version query path."""

from pathlib import Path

import pytest
from test_m1_store import commit, index, make_repo

from refbound import scoped_bm25
from refbound.database import initialize
from refbound.retrieval import query


def test_new_versions_cannot_change_historical_scoped_ranks(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "source")
    (repo / "answer.md").write_text("Cinnabar denotes K19 in the courier ledger.\n")
    for i in range(6):
        (repo / f"desk-{i}.md").write_text(f"Handoff handoff desk at station {i}.\n")
    db = tmp_path / "index.sqlite"
    initialize(db)
    index(db, repo, commit(repo, "first"), "1")

    def search() -> list[tuple[str, float]]:
        result = query(db, "example-pkg", "cinnabar handoff", pin="1", mode="bm25-scoped")
        assert result.verdict == "RANKED_CANDIDATES" and result.sufficiency == "not_assessed"
        return [(e.candidate_id, e.components["bm25"].score) for e in result.evidence]

    before = search()
    assert before
    for i in range(40):
        (repo / f"catalog-{i}.md").write_text(f"Cinnabar cinnabar paint at stall {i}.\n")
    index(db, repo, commit(repo, "second"), "2")
    assert search() == before


def test_scoped_budget_refuses_partial_ranking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path / "source")
    (repo / "notes.md").write_text("The first finding.\n\nA second item.\n")
    db = tmp_path / "index.sqlite"
    initialize(db)
    index(db, repo, commit(repo, "fixture"), "1")
    monkeypatch.setattr(scoped_bm25, "MAX_BYTES", 1)
    result = query(db, "example-pkg", "first finding", pin="1", mode="bm25-scoped")
    assert result.verdict == "RETRIEVAL_UNAVAILABLE" and not result.evidence
    assert result.diagnostics[0].code == "SCOPED_BM25_BUDGET_EXCEEDED"
