"""Development-only evidence decisions. No model or held-out cases."""

from dataclasses import replace

import pytest

from refbound.application import configured_policy
from refbound.inputs import RefboundError
from refbound.lifecycle import release_context
from refbound.policy import DEFAULT_POLICY, Decision, Thresholds, decide
from refbound.ranking import RetrievalSettings
from refbound.reranker import Relevance, RerankSettings
from refbound.signals import candidate_signals, facets
from refbound.store import Citation, CitationReference, SourceHeading

QUESTION = "What is the default upload timeout?"
DIRECT = "The default upload timeout is five seconds."
MIXED = (
    "Acme has a default upload timeout, meaning that if a connection is not established "
    "then an error is raised. " + DIRECT
)
COMPARE = "Acme has a default upload timeout, whereas Rival has no default upload timeout."
STATUS = "Is the deprecated `cache_dirs` option still available or was it removed?"
OLD = "The `cache_dirs` option is deprecated. It still works but will be removed later."
NEW = "The deprecated `cache_dirs` option was removed."


def passage(text: str, release: str = "", path: str = "notes.md") -> Citation:
    ref = CitationReference(
        "acme", "2.1", "example/acme", "a" * 40, "b" * 64, path, "c" * 64, 0, len(text), 2, 2
    )
    headings = (SourceHeading(release, 2, 1),) if release else ()
    return Citation(path, "c" * 64, headings, 0, len(text), 2, 2, text, reference=ref)


def decision(
    question: str,
    *sources: Citation,
    candidate: bool = True,
    lifecycle: bool = False,
    scores: tuple[float, ...] = (),
) -> Decision:
    parts = facets(question)
    by_id = {str(i): s for i, s in enumerate(sources)}
    rows = [
        candidate_signals(
            key,
            parts,
            question,
            None,
            source,
            Relevance(scores[i] if scores else 9 - i, False, False),
            frozenset({"dense", "bm25"}),
        )
        for i, (key, source) in enumerate(by_id.items())
    ]
    return decide(
        rows,
        parts,
        None,
        frozenset(),
        False,
        Thresholds(2, 0.7, 0.75),
        10,
        scoped_sources=by_id if candidate else None,
        resolve_lifecycle=lifecycle,
    )


def test_scoped_polarity_is_an_explicit_policy_choice() -> None:
    settings = RetrievalSettings()
    model = RerankSettings(profile="minilm-v1")
    baseline = configured_policy(DEFAULT_POLICY.with_name("minilm-v1.json"), settings, model)
    path = DEFAULT_POLICY.with_name("minilm-v2.json")
    candidate = configured_policy(path, settings, model)
    assert (
        baseline.fingerprint() == "5486b18101cb4c07f1076625543a97bc7adc2fc85006fe156447b4dcd0c45da5"
    )
    assert (
        candidate.fingerprint()
        == "60b7def9a571149c50779750b9848981177110d9cfa39f645d14cc3025afd1d1"
    )
    assert replace(candidate, decision_rules=baseline.decision_rules) == baseline
    with pytest.raises(RefboundError, match="does not match"):
        configured_policy(path, settings, RerankSettings())


def test_incidental_negation_does_not_veto_relevant_evidence() -> None:
    rows = (passage(MIXED), passage(DIRECT), passage(COMPARE))
    assert decision(QUESTION, *rows, candidate=False).signals.polarity_conflicts == 1
    assert decision(QUESTION, *rows).accepted == ("1",)
    assert decision(QUESTION, rows[0]).accepted == ("0",)
    borrowed = passage("Acme records errors, while Rival has no default upload timeout.")
    assert not decision(QUESTION, borrowed).accepted


@pytest.mark.parametrize(
    "conflict",
    [
        "There is no default upload timeout.",
        "The default upload timeout is not five seconds.",
        "The default upload timeout is not enforced when streaming.",
        "The default upload timeout applies, except when no account is active.",
        "Acme has a default upload timeout, while Acme has no default upload timeout.",
        "The default upload timeout is set, meaning the upload timeout is not optional.",
        "The default upload timeout is five seconds, so it is not always enforced.",
    ],
)
def test_direct_conditional_and_ambiguous_conflicts_still_block(conflict: str) -> None:
    for rows in [(passage(DIRECT), passage(conflict)), (passage(MIXED + " " + conflict),)]:
        result = decision(QUESTION, *rows)
        assert not result.accepted and result.signals.polarity_conflicts == 1


def test_only_a_later_documented_removal_supersedes_the_old_notice() -> None:
    old, new = passage(OLD, "1.9"), passage(NEW, "1.10 (March)")
    assert decision(STATUS, old).accepted == ("0",)
    assert decision(STATUS, old, new).accepted == ("1",)
    assert decision(STATUS, new, old).accepted == ("0",)
    for other in [
        passage(NEW),
        passage(NEW, "1.9"),
        passage(NEW, "2.2"),
        passage(NEW, "2.0", "other.md"),
        passage(NEW, "1.8"),
    ]:
        assert not decision(STATUS, old, other).accepted


def test_similar_replacement_does_not_establish_usability() -> None:
    replacement = passage("The deprecated `cache_dir` option is still available.")
    assert not decision(STATUS, replacement).accepted
    assert decision(STATUS, replacement, passage(NEW)).accepted == ("1",)
    assert not decision("Is the `cache_dirs` option usable?", passage(NEW), replacement).accepted
    for text in [
        "The `cache_dirs` option is deprecated. The `cache_dir` option still works.",
        "The `cache_dirs` option still works only in compatibility mode.",
        "The deprecated `cache_dirs` option was removed unless legacy mode is active.",
        "The deprecated `cache_dirs` option is scheduled for removal.",
        NEW + " It still works.",
        NEW + "\nIt is still available in compatibility mode.",
    ]:
        assert not decision(STATUS, passage(text)).accepted


def test_future_release_or_heading_alone_cannot_supply_the_answer() -> None:
    assert not decision(STATUS, passage(NEW, "2.2")).accepted
    comparison = passage("Acme records errors, while Rival has no default upload timeout.")
    assert not decision(
        QUESTION, replace(comparison, headings=(SourceHeading("Default upload timeout", 1, 1),))
    ).accepted


def test_lifecycle_policy_has_a_distinct_opt_in_fingerprint() -> None:
    settings = RetrievalSettings()
    model = RerankSettings(profile="minilm-v1")
    v2 = configured_policy(DEFAULT_POLICY.with_name("minilm-v2.json"), settings, model)
    v3 = configured_policy(DEFAULT_POLICY.with_name("minilm-v3.json"), settings, model)
    assert v3.fingerprint() == "7ffce770e11b63cd7098f089a14f0913de7860424d2f1d37884df220ccaa2401"
    assert replace(v3, decision_rules=v2.decision_rules) == v2


@pytest.mark.parametrize(
    "feature",
    [
        "Pending requests",
        "**Pending** connections",
        "[Future callbacks](api.md)",
        "Next steps",
        "Planned maintenance windows",
        "Pending requests: queue limits",
        "Callbacks (pending requests)",
        "Request states: `pending`, `running`, `done`",
        "Request states (pending, running, done)",
        "Request queues: `pending()`",
        "Request states: pending",
        "Request states: **pending**, done",
        "Request states ([pending](queue.md), done)",
        "Request states (unreleased)",
        "Request states: unknown",
        "Request states: TBD",
        "Request states: HTTP/2.0",
        "`pending`",
        "`pending()`",
        "`Unreleased: queues`",
        "`queue(only, pending)`",
    ],
)
def test_feature_inherits_nearest_release_even_when_ranked_second(feature: str) -> None:
    older = passage(OLD, "1.0")
    for parent, expected in [("2.0", ("1",)), ("2.2", ("0",)), ("Not yet released", ("0",))]:
        newer = replace(
            passage(NEW),
            headings=(
                SourceHeading("Changelog", 1, 1),
                SourceHeading(parent, 2, 3),
                SourceHeading(feature, 3, 5),
            ),
        )
        assert decision(STATUS, older, newer, lifecycle=True).accepted == expected


@pytest.mark.parametrize(
    ("parent", "child", "expected"),
    [
        ("1.0", "2.0", "2.0"),
        ("2.2", "Changes in 2.1", "2.1"),
        ("Unreleased", "Release 2.0", "excluded"),
        ("**Unreleased** (work in progress)", "Release 2.0", "excluded"),
        ("[Unreleased](plan.md): breaking changes", "2.0", "excluded"),
        ("2.0 (not yet released, subject to change)", "Release 2.1", "excluded"),
        ("2.0", "Release 2.1: not yet released", "excluded"),
        ("2.0", "Release 2.1: not yet released.", "excluded"),
        ("2.0", "Release 2.1: **not yet released!**", "excluded"),
        ("2.0", "2.1 (not yet released..., subject to change)", "excluded"),
        ("2.0", "2.1 [Unreleased…]", "excluded"),
        ("2.0", "2.1 (planned for next month)", "excluded"),
        ("2.0", "2.1: scheduled for June 2027.", "excluded"),
        ("Not yet released.", "2.1 (published)", "excluded"),
        ("2.0", "Release 2.1: release status uncertain", "unresolved"),
        ("2.0", "Release 2.1: or a later release", "unresolved"),
        ("2.0", "2.1 (publication under review)", "unresolved"),
        ("2.0", "2.1 (release status: `unknown`)", "unresolved"),
        ("2.0", "2.1 (published, or a later release)", "unresolved"),
        ("2.0", "2.1 (published?)", "unresolved"),
        ("2.0", "2.1 (published, date not confirmed)", "unresolved"),
        ("2.0", "2.1 (2024-12-06, release status uncertain)", "unresolved"),
        ("2.0", "2.1 (2025-02-29)", "unresolved"),
        ("2.0", "2.1 (31st November, 2024)", "unresolved"),
        ("2.0", "2.1 (2024-02-29)", "2.1"),
        ("2.0", "2.1 (May 1, 2025)", "2.1"),
        ("2.0", "2.1 (6 Dec 2024)", "2.1"),
        ("2.0", "2.1 (published).", "2.1"),
        ("2.0", "2.1 (release status: published)", "2.1"),
        ("2.0", "2.1 (released on 6th December, 2024)", "2.1"),
        ("2.0", "2.1 (release date: 2024-12-06)", "2.1"),
        ("2.0", "2.1 (released, 2024-12-06)", "2.1"),
        ("2.0", "v2.1.0.0: published.", "2.1.0.0"),
        ("2.0", "v2.1.0.1: published.", "excluded"),
        ("2.0", "v2.10 (published)", "excluded"),
        ("2.0", "2.2 (6th December, 2024)", "excluded"),
        ("2.0", "2.1 (subject to change, unreleased)", "excluded"),
        ("2.0", "2.1 Unreleased", "excluded"),
        ("2.0", "2.1 (not yet released to PyPI)", "excluded"),
        ("2.0", "2.1 (unreleased as of today)", "excluded"),
        ("2.0", "2.1 (unreleased build)", "excluded"),
        ("2.0", "2.1 (not yet released / work in progress)", "excluded"),
        ("2.0", "Not yet released (may change)", "excluded"),
        ("2.0", "2.1 (released)", "2.1"),
        ("2.0", "2.1 (pending requests)", "2.1"),
        ("2.0", "2.1 (`pending`)", "2.1"),
        ("2.0", "Release 2.1: `pending()`", "2.1"),
        ("2.0", "2.1 (``state(`x`, pending)``)", "2.1"),
        ("2.0", "2.1 (pending)", "excluded"),
        ("2.0", "2.1 (pending, running, done)", "ambiguous"),
        ("2.0", "Pending: changes to the client", "ambiguous"),
        ("2.0", "2.1 (not yet released, target 3.0)", "excluded"),
        ("2.0", "2.1 (release status unclear)", "unresolved"),
        ("2.0", "Not-yet-released: changes", "excluded"),
        ("2.0", "Work-in-progress (preview)", "excluded"),
        ("2.0", "Added in 2.1", "2.1"),
        ("2.0", "Release notes: unreleased", "excluded"),
        ("2.0", "Breaking changes in `2.1` (**not yet released**, preview)", "excluded"),
        ("2.0", "Changes in [2.1](notes.md) (pending)", "excluded"),
        ("2.0", "Release 2.1 (1st January, 2025)", "2.1"),
        ("2.0", "Release 2.1 (1st May 2025)", "2.1"),
        ("2.0", "Release 2.1 (or 2.2)", "ambiguous"),
        ("2.0", "Release 2.1 (or 3)", "ambiguous"),
        ("2.0", "Changes from 1 to 3", "ambiguous"),
        ("2.0", "2 - 3", "ambiguous"),
        ("2.0", "[2.1] - 2024-01-01", "2.1"),
        ("2.0", "Changes from 1.0 to 2.1 (pending)", "ambiguous"),
        ("2.0", "2.1 (TBD, subject to change)", "unresolved"),
        ("2.0", "2.1 (release date TBD)", "unresolved"),
        ("2.0", "2.1 (release status unknown)", "unresolved"),
        ("2.0", "2.1 (target date TBD)", "unresolved"),
        ("2.0", "Release TBD: breaking changes", "unresolved"),
        ("2.0", "Not yet released", "excluded"),
        ("2.0", "**Not yet released:**", "excluded"),
        ("2.0", "Breaking changes in the next release", "excluded"),
        ("2.0", "Future releases", "excluded"),
        ("2.0", "Release pending", "excluded"),
        ("2.0", "2.2", "excluded"),
        ("2.0", "Planned changes in 2.1", "excluded"),
        ("2.0", "Release TBD", "unresolved"),
        ("2.0", "2.1 (TBD)", "unresolved"),
        ("2.0", "Changes from 1.0 to 2.1", "ambiguous"),
        ("Only for local clients", "2.0", "ambiguous"),
    ],
)
def test_release_context_across_heading_levels(parent: str, child: str, expected: str) -> None:
    source = replace(
        passage(NEW),
        headings=(
            SourceHeading(parent, 1, 1),
            SourceHeading(child, 2, 2),
            SourceHeading("Pending requests", 3, 3),
        ),
    )
    assert str(release_context(source)) == expected


@pytest.mark.parametrize(
    "heading", ["Release TBD", "Release 2.0: release status uncertain", "2.0 (or a later release)"]
)
def test_unplaced_change_cannot_be_silently_skipped_or_promoted(heading: str) -> None:
    older = passage(OLD, "1.0")
    undated = passage(NEW, heading)
    for scores in [(9.0, 8.0), (9.0, 1.0)]:
        result = decision(STATUS, older, undated, lifecycle=True, scores=scores)
        assert not result.accepted and result.signals.score_margin is None
    unrelated = passage(NEW.replace("cache_dirs", "cache_files"), heading)
    assert decision(STATUS, older, unrelated, lifecycle=True).accepted == ("0",)
    assert decision(STATUS, older, passage(OLD, heading), lifecycle=True).accepted == ("0",)


def test_lifecycle_before_selection_and_score_floor() -> None:
    q = "Is the deprecated `cache_dirs` option still available?"
    older = passage(OLD, "1.9")
    newer = passage(NEW, "1.10")
    assert decision(q, older, newer).accepted == ("0",)
    for question in [
        q,
        STATUS,
        "Can I still use the `cache_dirs` option?",
        "Does cache_dirs still work?",
    ]:
        assert decision(question, older, newer, lifecycle=True).accepted == ("1",)
        assert decision(question, newer, older, lifecycle=True).accepted == ("0",)
        assert decision(question, older, lifecycle=True).accepted == ("0",)
        assert decision(question, older, passage(NEW, "2.2"), lifecycle=True).accepted == ("0",)
        for conflict in (
            passage(NEW),
            passage(NEW, "1.9"),
            passage(NEW, "Changes from 1.9 to 2.2"),
            passage(NEW, "2.0", "other.md"),
        ):
            assert not decision(question, older, conflict, lifecycle=True).accepted
        # The ninth result scores 1.0. It can prevent a stale answer but
        # cannot be promoted to evidence by the chronological check.
        gap = [passage("Other subject.")] * 7
        assert not decision(question, older, *gap, newer, lifecycle=True).accepted


@pytest.mark.parametrize(
    "heading",
    [
        "2.2",
        "Breaking changes in 2.2",
        "Changes in **2.2**",
        "Unreleased",
        "Upcoming 2.2",
        "Not yet released",
        "Next version",
        "Changelog",
        "Release TBD",
    ],
)
def test_future_notices_neither_supply_nor_displace_a_current_answer(heading: str) -> None:
    excluded = passage(NEW, heading)
    current = passage(OLD, "Breaking changes in 2.1")
    assert not decision(STATUS, excluded, lifecycle=True).accepted
    assert decision(STATUS, excluded, current, lifecycle=True).accepted == ("1",)
    assert decision(STATUS, current, excluded, lifecycle=True).accepted == ("0",)


@pytest.mark.parametrize("heading", ["Breaking changes in 2.2", "Not yet released", "Changelog"])
def test_margin_applies_to_competing_in_scope_notices(heading: str) -> None:
    current = passage(OLD, "2.1")
    future = passage(NEW, heading)
    earlier = passage(OLD, "1.9")
    result = decision(STATUS, future, current, earlier, lifecycle=True, scores=(9.5, 9.4, 7.4))
    assert result.accepted == ("1",)
    assert result.signals.top_score == 9.4 and result.signals.score_margin == 2.0
    close = decision(STATUS, future, current, earlier, lifecycle=True, scores=(10, 9.4, 9.3))
    assert not close.accepted and close.signals.score_margin == pytest.approx(0.1)
    assert not decision(STATUS, future, current, lifecycle=True, scores=(8, 1.9)).accepted
    assert decision(STATUS, future, current, lifecycle=True, scores=(8, 2.0)).accepted == ("1",)
    for runner_up, passes in [(8.25, True), (8.2501, False)]:
        result = decision(
            STATUS, future, current, earlier, lifecycle=True, scores=(10.0, 9.0, runner_up)
        )
        assert bool(result.accepted) == passes
