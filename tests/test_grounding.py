"""Answer checks on synthetic accepted passages, separate from retrieval decisions."""

import pytest
from test_polarity import NEW, OLD, passage

from refbound.grounding import Claim, grounded_claim, lifecycle_answers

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
