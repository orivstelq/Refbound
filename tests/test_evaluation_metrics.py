from dataclasses import asdict, replace
from math import log2
from pathlib import Path

import pytest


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
