"""Answer checks on synthetic accepted passages, separate from retrieval decisions."""

from dataclasses import replace

import pytest
from test_polarity import NEW, OLD, passage

from refbound.grounding import Claim, direct_rationale, grounded_claim, lifecycle_answers
from refbound.store import SourceHeading

STATUS = "Is the deprecated `cache_dirs` option still available or was it removed"
APP = "Is the deprecated `app` argument still supported or has it been removed"
REMOVED = "The deprecated `app` argument has now been removed."
DISABLE = "How do I disable timeouts for an individual request"
SET = "How do I set a timeout for an individual request"
SETTING = "httpx.get(url, timeout=10.0)"
DISABLING = "httpx.get(url, timeout=None)"
BOTH = (
    f"You can set timeouts for an individual request:\n\n```python\n{SETTING}\n```\n\n"
    f"Or disable timeouts for an individual request:\n\n```python\n{DISABLING}\n```\n"
)


def test_exact_subject_and_state_come_from_the_release_notice() -> None:
    text = "* The `apps` argument is still supported.\n* " + REMOVED
    sources = {"S1": passage(text, "2.0")}
    assert lifecycle_answers((APP, DISABLE), sources) == {APP: Claim(REMOVED, "S1")}
    old = passage(OLD, "1.9")
    assert lifecycle_answers((STATUS,), {"S1": old}) == {STATUS: Claim(OLD, "S1")}
    versions = {"S1": old, "S2": passage(NEW, "2.0")}
    assert lifecycle_answers((STATUS,), versions) == {STATUS: Claim(NEW, "S2")}


@pytest.mark.parametrize(
    ("text", "version"),
    [
        ("The `app` argument is deprecated.", "2.0"),
        ("The `app` argument will be removed in the future.", "2.0"),
        ("The `app` argument still works only for legacy clients.", "2.0"),
        ("The `app` argument was removed unless legacy mode is enabled.", "2.0"),
        ("The `app` argument is deprecated. The `apps` argument still works.", "2.0"),
        ("The `apps` argument has now been removed.", "2.0"),
        (REMOVED + " It still works.", "2.0"),
        ("Only for legacy clients:\n\n* " + REMOVED, "2.0"),
        (REMOVED, "2.2"),
        (REMOVED, "Release 3"),
        ("The `app` argument still works until 2.0.", "1.9"),
        (REMOVED, "Unreleased"),
    ],
)
def test_no_unqualified_status_from_ambiguous_or_future_evidence(text: str, version: str) -> None:
    assert lifecycle_answers((APP,), {"S1": passage(text, version)}) == {APP: None}


def test_deprecation_does_not_imply_removal_or_usability() -> None:
    question = "Has the `app` argument been deprecated"
    text = "The `app` argument is now deprecated and will raise warnings."
    sources = {"S1": passage(text)}
    assert lifecycle_answers((question, APP), sources) == {question: Claim(text, "S1"), APP: None}
    assert lifecycle_answers((question,), {"S1": passage(text, "2.2")}) == {question: None}


@pytest.mark.parametrize(
    "proposed",
    [
        "You can set timeouts for an individual request using the `timeout` parameter "
        "in the `httpx.get()` or `httpx.get_json()` methods.",
        SETTING,
        DISABLING,
    ],
)
def test_invented_method_or_wrong_action_uses_only_the_responsive_example(proposed: str) -> None:
    claims = (Claim(proposed, "S1"),)
    sources = {"S1": passage(BOTH)}
    assert grounded_claim(DISABLE, claims, sources) == Claim(DISABLING, "S1")
    assert grounded_claim(SET, claims, sources) == Claim(SETTING, "S1")


def test_matching_code_elsewhere_cannot_rescue_an_irrelevant_citation() -> None:
    wrong = passage(BOTH.split("Or disable")[0])
    sources = {"S1": wrong, "S2": passage(BOTH)}
    assert grounded_claim(DISABLE, (Claim(DISABLING, "S1"),), sources) is None
    invented = "How do I disable timeouts for an individual request with `httpx.get_json()`"
    assert grounded_claim(invented, (Claim(DISABLING, "S2"),), sources) is None


def test_never_publish_a_substring_that_drops_the_condition() -> None:
    question = "What is the default request timeout"
    text = "The default request timeout is 5 seconds only when streaming."
    claims = (Claim("The default request timeout is 5 seconds.", "S1"),)
    assert grounded_claim(question, claims, {"S1": passage(text)}) == Claim(text, "S1")


def test_same_subject_in_an_opposite_or_conditional_instruction_is_insufficient() -> None:
    claims = (Claim(DISABLING, "S1"),)
    for label in (
        "Enable timeouts for an individual request",
        "Do not disable timeouts for an individual request",
        "Disable timeouts for an individual request only in test mode",
    ):
        text = f"{label}:\n\n```python\n{DISABLING}\n```\n"
        assert grounded_claim(DISABLE, claims, {"S1": passage(text)}) is None


def test_inline_labels_can_distinguish_self_contained_alternatives() -> None:
    question = "How do I disable caching on a client"
    line = "client = Client(cache=False)  # Disable caching."
    text = f"Configure a client:\n\n```python\nclient = Client()  # Enable caching.\n{line}\n```\n"
    claims = (Claim("client = Client()", "S1"),)
    assert grounded_claim(question, claims, {"S1": passage(text)}) == Claim(line, "S1")


def test_do_not_assemble_an_answer_from_disconnected_mentions() -> None:
    text = "The default timeout is five seconds. A request can fail."
    claims = (Claim(text, "S1"),)
    assert (
        grounded_claim("What is the default request timeout", claims, {"S1": passage(text)}) is None
    )


@pytest.mark.parametrize("sep", [" ", "\n", "\n\n", "\r\n\r\n"])
def test_continuation_cannot_turn_a_conflict_into_a_removal(sep: str) -> None:
    for after in ["It still works.", "This only applies to local clients."]:
        source = passage(NEW + sep + after)
        assert lifecycle_answers((STATUS,), {"S1": source}) == {STATUS: None}


def test_unrelated_reason_does_not_explain_the_requested_value() -> None:
    question = "Why is the default request timeout 30 seconds"
    value = "The default request timeout is 30 seconds."
    proposed = (Claim(value, "S1"),)
    for text in (
        value,
        value + " The cache is disabled because it uses too much memory.",
        value + " The cache is disabled. This is because the disk is full.",
    ):
        assert grounded_claim(question, proposed, {"S1": passage(text)}) is None
    text = value + " This is because a slow request can hold up the queue."
    assert grounded_claim(question, proposed, {"S1": passage(text)}) == Claim(text, "S1")


def test_a_removed_keyword_blocks_its_historical_shortcut() -> None:
    q = "Is the `app=...` shortcut deprecated"
    prior = "The `app=...` shortcut has been deprecated."
    sources = {
        "S1": passage(prior, "1.9"),
        "S2": passage(REMOVED.replace("`app`", "`apps`"), "2.0"),
    }
    assert lifecycle_answers((q,), sources) == {q: Claim(prior, "S1")}
    sources["S2"] = passage(REMOVED, "2.0")
    assert lifecycle_answers((q,), sources) == {q: None}


@pytest.mark.parametrize("sep", [" ", "\n", "\n\n", "\r\n\r\n"])
@pytest.mark.parametrize(
    "formatted",
    [
        "Compatibility mode still supports it.",
        "**Compatibility mode** still supports it.",
        "[Compatibility mode](../guide.md) still supports it.",
        "Compatibility mode [still **supports** it](https://example.org).",
    ],
)
def test_mode_exception_keeps_its_subject(sep: str, formatted: str) -> None:
    source = passage(NEW + sep + formatted)
    expected = NEW + " Compatibility mode still supports it."
    assert lifecycle_answers((STATUS,), {"S1": source}) == {STATUS: Claim(expected, "S1")}


@pytest.mark.parametrize(
    "after",
    [
        "**It still works.**",
        "[This only applies to local clients.](guide.md)",
        "The client also accepts another option. It still works in compatibility mode.",
        "Compatibility mode still supports the replacement.",
    ],
)
def test_unclear_exceptions_cannot_be_dropped(after: str) -> None:
    for sep in (" ", "\n", "\n\n"):
        source = passage(NEW + sep + after)
        assert lifecycle_answers((STATUS,), {"S1": source}) == {STATUS: None}


@pytest.mark.parametrize(
    "title",
    [
        "1.9",
        "2.1",
        "Breaking changes in 1.9",
        "Breaking changes in 2.1",
        "Release notes for [2.1](release.md)",
    ],
)
def test_applicable_release_can_supply_a_notice(title: str) -> None:
    sources = {"S1": passage(NEW, title)}
    assert lifecycle_answers((STATUS,), sources) == {STATUS: Claim(NEW, "S1")}


@pytest.mark.parametrize(
    "title", ["2.2", "Breaking changes in 2.2", "**Unreleased**", "Upcoming 3.0"]
)
def test_excluded_release_cannot_override_the_current_statement(title: str) -> None:
    sources = {"S1": passage(NEW, title)}
    assert lifecycle_answers((STATUS,), sources) == {STATUS: None}
    sources["S2"] = passage(OLD, "2.1")
    assert lifecycle_answers((STATUS,), sources) == {STATUS: Claim(OLD, "S2")}


def test_ambiguous_release_order_must_block_an_answer() -> None:
    for source in [
        passage(NEW, "Breaking changes in 1.9 and 2.2"),
        passage(NEW, "Migration from 2.0 to 2.1"),
        replace(
            passage(NEW),
            headings=(SourceHeading("1.9", 1, 1), SourceHeading("2.0", 2, 2)),
        ),
    ]:
        sources = {"S1": source, "S2": passage(OLD, "2.1")}
        assert lifecycle_answers((STATUS,), sources) == {STATUS: None}


@pytest.mark.parametrize(
    "why",
    [
        "Why is the default request timeout 30 seconds",
        "Explain why the default request timeout is 30 seconds",
        "Give a reason for the default request timeout of 30 seconds",
        "What is the rationale behind the default request timeout of 30 seconds",
    ],
)
@pytest.mark.parametrize("join", [", and ", " while ", " but ", "; "])
def test_rationale_must_attach_to_the_requested_proposition(why: str, join: str) -> None:
    value = "The default request timeout is 30 seconds"
    text = value + join + "logging is disabled because disk space is limited."
    proposals = (Claim(value, "S1"),)
    assert grounded_claim(why, proposals, {"S1": passage(text)}) is None
    text = "Logging is disabled" + join + value.lower() + " because long waits block workers."
    assert grounded_claim(why, proposals, {"S1": passage(text)}) == Claim(text, "S1")


@pytest.mark.parametrize(
    "qualification",
    [
        "- **Exception:** It is still available in compatibility mode.",
        "1. [Exception](guide.md): It is still available in compatibility mode.",
        "**Exception:**\n\n* It is still available in compatibility mode.",
        "* **Note:**\n  * It is still available in compatibility mode.",
        "**Compatibility:** [It is still available in compatibility mode.](guide.md)",
        "It is still available **in compatibility mode**.",
    ],
)
def test_related_exception_is_part_of_the_claim(qualification: str) -> None:
    source = passage(NEW + "\n\n" + qualification)
    result = lifecycle_answers((STATUS,), {"S1": source})[STATUS]
    assert result is not None and result.citation_id == "S1"
    assert result.text.startswith(NEW)
    assert result.text.endswith("It is still available in compatibility mode.")


@pytest.mark.parametrize("subject", ["It", "`cache_dirs`", "`cache_dir`"])
def test_labeled_exception_must_refer_to_the_same_option(subject: str) -> None:
    condition = f"Exception: {subject} remains available in compatibility mode."
    result = lifecycle_answers((STATUS,), {"S1": passage(f"{NEW}\n\n- {condition}")})
    if subject == "`cache_dir`":
        assert result == {STATUS: None}
    else:
        assert result == {STATUS: Claim(f"{NEW} {condition}", "S1")}


def test_nested_restriction_stays_with_its_parent() -> None:
    source = passage(f"- {NEW}\n  - Local builds can keep using the old spelling.")
    assert lifecycle_answers((STATUS,), {"S1": source}) == {STATUS: None}


@pytest.mark.parametrize(
    "qualification",
    [
        "- **Exception:** It still works.",
        "- **Compatibility:** The replacement still works.",
        "- **Note:** Only for legacy clients.",
        "- See the replacement.\n- **Exception:** It still works in compatibility mode.",
        "- **Exception:** It is still available in compatibility mode.\n- Unless disabled.",
    ],
)
def test_unresolved_qualification_blocks_unconditional_answer(qualification: str) -> None:
    source = passage(NEW + "\n\n" + qualification)
    assert lifecycle_answers((STATUS,), {"S1": source}) == {STATUS: None}


@pytest.mark.parametrize(
    "heading",
    [
        "Not yet released",
        "Not released yet",
        "**To be released**",
        "Next version",
        "[Forthcoming](plan.md)",
        "In development",
        "Planned for 2.1",
        "2.1 (pending)",
    ],
)
def test_planned_release_cannot_establish_status(heading: str) -> None:
    sources = {"S1": passage(NEW, heading)}
    assert lifecycle_answers((STATUS,), sources) == {STATUS: None}
    sources["S2"] = passage(OLD, "Changes in 2.1")
    assert lifecycle_answers((STATUS,), sources) == {STATUS: Claim(OLD, "S2")}


@pytest.mark.parametrize(
    ("path", "heading"),
    [
        ("CHANGELOG.md", "Removed"),
        ("docs/changes.md", ""),
        ("guide.md", "Release notes"),
        ("guide.md", "Breaking changes"),
        ("guide.md", "Changelog"),
    ],
)
def test_undated_history_requires_independent_applicable_evidence(path: str, heading: str) -> None:
    sources = {"S1": passage(NEW, heading, path)}
    assert lifecycle_answers((STATUS,), sources) == {STATUS: None}
    sources["S2"] = passage(OLD, "2.1", path)
    assert lifecycle_answers((STATUS,), sources) == {STATUS: Claim(OLD, "S2")}
    assert lifecycle_answers((STATUS,), {"S1": passage(NEW, "Options", "guide.md")}) == {
        STATUS: Claim(NEW, "S1")
    }


@pytest.mark.parametrize(
    "aside",
    [
        "(logging is disabled because disk space is limited)",
        "(debug output (logging is disabled because disk space is limited))",
        "[logging is disabled because disk space is limited]",
        "with logging disabled because disk space is limited",
        "(the default request timeout of 30 seconds is logged because debugging is on)",
        "and the default request timeout is 60 seconds because the server is slow",
    ],
)
def test_nested_reason_cannot_borrow_outer_proposition(aside: str) -> None:
    question = "Why is the default request timeout 30 seconds"
    text = f"The default request timeout is 30 seconds {aside}."
    assert grounded_claim(question, (Claim(text, "S1"),), {"S1": passage(text)}) is None


@pytest.mark.parametrize(
    "reason",
    [
        "(because longer waits block workers)",
        "(to prevent long waits)",
        "(this is because longer waits block workers)",
        "because longer waits block workers",
    ],
)
def test_direct_reason_can_be_parenthetical(reason: str) -> None:
    question = "Why is the default request timeout 30 seconds"
    text = f"The default request timeout is 30 seconds {reason}."
    claim = Claim(text, "S1")
    assert grounded_claim(question, (claim,), {"S1": passage(text)}) == claim


def test_direct_answer_requires_one_complete_independent_explanation() -> None:
    value = "What is the default request timeout"
    why = "Why is the default request timeout 30 seconds"
    text = "The default request timeout is 30 seconds because longer waits block workers."
    source = passage(text)
    assert direct_rationale((value, why), {"S1": source}) == Claim(text, "S1")
    assert direct_rationale(("What are workers", why), {"S1": source}) is None
    assert direct_rationale((value, why), {"S1": source, "S2": source}) is None
    assert (
        direct_rationale((value, why), {"S1": passage(text + " Only for local clients.")}) is None
    )
    unrelated = "The default request timeout is 30 seconds (logging is on because debugging is on)."
    assert direct_rationale((value, why), {"S1": passage(unrelated)}) is None
