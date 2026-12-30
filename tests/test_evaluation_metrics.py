from dataclasses import asdict, replace
from math import log2
from pathlib import Path
from typing import Any

import pytest

from refbound.store import Citation


def test_canonical_rank_metrics_and_duplicate_anchors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))
    from evaluation_metrics import SnapshotIdentity, SourceSpan, rank_metrics

    scope = SnapshotIdentity("Some_Pkg", "2.31.0", "upstream/source", "a" * 40)
    first = SourceSpan(scope, "docs/reference.rst", "b" * 64, 20, 40)
    second = replace(first, start=60, end=80)
    good = {
        **asdict(scope),
        "version": "2.31",
        "source_path": first.path,
        "source_sha256": first.digest,
        "start_byte": 10,
        "end_byte": 50,
    }
    ranks = [
        [dict(good, version="2.31.1")],
        [dict(good, commit="f" * 40)],
        [dict(good, repository="fork/source")],
        [dict(good, source_path="other.rst")],
        [dict(good, source_sha256="f" * 64), good, good],
        [good],
        [dict(good, start_byte=59, end_byte=80)],
    ]
    metrics = rank_metrics(ranks, [first, second, first])
    assert metrics == pytest.approx([0.5, 1 / 5, (1 / log2(6) + 1 / 3) / (1 + 1 / log2(3))])
    assert rank_metrics([[]] * 10 + [[good]], [first]) == [0, 0, 0]
    assert rank_metrics([[dict(good, end_byte=39)]], [first]) == [0, 0, 0]
    assert rank_metrics([], []) is None
    assert not scope.matches(dict(good, version=">=2"))


def test_demo_and_topic_groups_are_excluded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))
    from evaluation_metrics import (
        DatasetItem,
        SnapshotIdentity,
        SourceSpan,
        check_isolation,
        demo_spans,
    )

    scope = SnapshotIdentity("alpha", "1.0", "upstream/alpha", "a" * 40)
    span = SourceSpan(scope, "overview.mdx", "c" * 64, 30, 45)
    browser = {
        "libraries": [
            {
                "package": scope.package,
                "repository": scope.repository,
                "versions": [
                    {
                        "version": "0.9",
                        "commit": "b" * 40,
                        "files": [
                            {
                                "path": span.path,
                                "source_sha256": span.digest,
                                "passages": [{"bytes": [0, 40]}],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    case = DatasetItem(
        "r1", "alpha", "timing", "Does the client close every idle connection?", (span,)
    )
    with pytest.raises(ValueError, match="browser corpus"):
        check_isolation([case], [], demo_spans(browser))
    with pytest.raises(ValueError, match="exposed case"):
        check_isolation([case], [replace(case, id="old", question="When is the timeout?")], [])
    with pytest.raises(ValueError, match="exposed case"):
        check_isolation([case], [replace(case, package="other", id="old", anchors=())], [])
    related = replace(case, id="r2", group="closing", anchors=())
    with pytest.raises(ValueError, match="require one group"):
        check_isolation([case, related], [], [])
    with pytest.raises(ValueError, match="duplicate question"):
        check_isolation([case, replace(case, id="r2")], [], [])
    check_isolation([replace(case, anchors=(replace(span, start=40),))], [], demo_spans(browser))


def test_semantic_windows_keep_full_parent_for_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))
    import semantic_answers

    quote = ("Unicode café reference note. " * 48).rstrip() + "\r\n\r\n"
    statement = "The cache timeout is 15 seconds."
    quote += statement + "\r\n\r\n"
    quote += ("The cache remains disabled during recovery. " * 31).rstrip() + "\r\n"
    citation = Citation("guide.md", "f" * 64, (), 0, len(quote.encode()), 1, 5, quote)
    question = "What is the cache timeout?"
    case = {"question": question, "package": "example", "version": "1.0"}
    start, end = semantic_answers.source_window(question, citation)
    assert quote.encode()[start:end].decode() == statement + "\r\n"
    assert semantic_answers.source_window(
        question, replace(citation, source_path="migration.rst")
    ) == (0, len(quote.encode()))

    model_inputs: list[dict[str, Any]] = []

    def complete(
        port: int, system: str, data: dict[str, Any], schema: object
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        model_inputs.append(data)
        if system == semantic_answers.VERIFY:
            return {"supported": [True]}, {}
        return {"answers": [{"sources": [1], "answer": statement}]}, {}

    monkeypatch.setattr(semantic_answers, "complete", complete)
    result = semantic_answers.analyze(0, case, (citation,), excerpt=True, windowed=True)
    assert result["supported"] == [True]
    assert model_inputs[0]["passages"][1]["text"] == statement + "\r\n"
    assert model_inputs[1]["claims"][0]["sources"][0]["text"] == quote


def test_semantic_excerpt_rejects_unquoted_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))
    import semantic_answers

    quote = "The idle timeout is 15 seconds."
    citation = Citation("guide.md", "f" * 64, (), 0, len(quote), 1, 1, quote)
    case = {"question": "What is the idle timeout?", "package": "example", "version": "1.0"}

    def complete(
        port: int, system: str, data: object, schema: object
    ) -> tuple[object, dict[str, Any]]:
        assert system != semantic_answers.VERIFY
        return {"answers": [{"sources": [1], "answer": "The idle timeout is 30 seconds."}]}, {}

    monkeypatch.setattr(semantic_answers, "complete", complete)
    result = semantic_answers.analyze(0, case, (citation,), excerpt=True, windowed=False)
    assert result["rejected_nonverbatim"] == [0]
    assert result["supported"] == [False]


def test_valid_citation_is_not_semantic_credit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))
    from qualification_metrics import semantic_credit

    flags = dict(
        emitted=True,
        replayed=True,
        entailed=True,
        responsive=True,
        complete=True,
        missing_identified=False,
    )
    assert semantic_credit("negative", "SUFFICIENT_EVIDENCE", **flags)
    for key in ("replayed", "entailed", "responsive", "complete"):
        assert not semantic_credit("full", "SUFFICIENT_EVIDENCE", **{**flags, key: False})
    assert not semantic_credit("partial", "PARTIAL_EVIDENCE", **flags)
    assert not semantic_credit(
        "partial", "SUFFICIENT_EVIDENCE", **{**flags, "missing_identified": True}
    )
    assert not semantic_credit("none", "GENERATION_UNAVAILABLE", **{**flags, "emitted": False})
    assert not semantic_credit(
        "unavailable", "INSUFFICIENT_EVIDENCE", **{**flags, "emitted": False}
    )


def test_bootstrap_keeps_pairs_and_absolute_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))
    from qualification_metrics import Pair, comparison

    rows = [
        Pair(
            str(i),
            str(i // 2),
            str(i // 10),
            "negative" if i < 12 else "partial" if i < 22 else "full",
            i < 41,
            i < 41,
        )
        for i in range(60)
    ]
    pins = {(str(i), v) for i in range(6) for v in ("1", "2")}
    report = comparison(rows, pins)
    assert report["lower"] == 0 and not report["passed"]
    with pytest.raises(ValueError):
        comparison(rows[:-1], pins)
    with pytest.raises(ValueError):
        comparison(rows, {("1", "1")})


def test_compound_declaration_changes_need_every_distinct_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))
    from v110_eval import expected_changes

    case: dict[str, Any] = {"label": "PARAMETER_REMOVED", "impact": "BREAKING"}
    assert expected_changes(case) == [("PARAMETER_REMOVED", "BREAKING")]
    removal = ["PARAMETER_REMOVED", "BREAKING"]
    addition = ["PARAMETER_ADDED", "BREAKING"]
    case["expected_changes"] = [removal, addition]
    assert expected_changes(case) == [
        ("PARAMETER_ADDED", "BREAKING"),
        ("PARAMETER_REMOVED", "BREAKING"),
    ]
    for invalid in ([], [removal, removal], [addition], [removal, "bad"]):
        case["expected_changes"] = invalid
        with pytest.raises(ValueError):
            expected_changes(case)
