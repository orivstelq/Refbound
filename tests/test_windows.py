from dataclasses import replace

import pytest

from refbound.annotations import optional_equivalent
from refbound.propositions import explicit_proposition
from refbound.registry import CATALOGUE, LIBRARIES, get_release
from refbound.store import Citation, CitationReference
from refbound.support import exclusive, responsive
from refbound.windows import Window, windows


def source(text: str) -> Citation:
    start = 19
    end = start + len(text.encode())
    ref = CitationReference(
        "unknownlib",
        "1",
        "example/library",
        "a" * 40,
        "b" * 64,
        "guide.md",
        "c" * 64,
        start,
        end,
        3,
        9,
    )
    return Citation(ref.source_path, ref.source_sha256, (), start, end, 3, 9, text, reference=ref)


def test_windows_replay_original_utf8_with_context() -> None:
    parent = source(
        "An introduction in français.\r\n\r\nUse this setting:\r\n\r\n"
        "```py\r\nrun(2)\r\n```\r\n\r\nUnless recovery is active.\r\n\r\n"
        "|Name|Value|\n|---|---|\n|a|b|\n"
    )
    parts = list(windows("one", parent))
    example = next(w for w in parts if w.kind == "code")
    assert example.read(parent).startswith("Use this setting:\r\n")
    assert example.read(parent).endswith("Unless recovery is active.\r\n")
    assert example.start == parent.start_byte + len("An introduction in français.\r\n\r\n".encode())
    assert parts[-1].kind == "table"
    with pytest.raises(ValueError):
        replace(example, start=0).read(parent)


def test_long_code_does_not_hide_later_prohibition() -> None:
    parent = source(
        "```python\n"
        + "transform(4)\n" * 400
        + "```\n\n* The `blue` and `green` settings are mutually exclusive.\n"
    )
    (unit,) = windows("one", parent)
    assert unit.kind == "entry"
    question = "Can I use both blue and green"
    assert responsive(question, parent, unit) and exclusive(question, unit.read(parent))
    assert not exclusive(question, "The blue and green settings are not mutually exclusive.")
    assert not exclusive(
        question, "The blue and green settings are mutually exclusive unless paired."
    )
    assert not exclusive(question, "The blue and greenfield settings are mutually exclusive.")
    assert not exclusive(question, "The orange and green settings are mutually exclusive.")


def test_uncited_or_unresponsive_facts_do_not_establish_a_facet() -> None:
    parent = source("The cache interval defaults to thirty seconds.")
    unit = next(windows("one", parent))
    for q in (
        "Why does the cache interval default to thirty seconds",
        "Where is the cache interval configured",
        "What is my deployed cache interval",
        "Is the cache interval 99 seconds",
    ):
        assert not responsive(q, parent, unit)
    assert not responsive(
        "What is the default cache interval", replace(parent, reference=None), unit
    )
    with pytest.raises(ValueError):
        Window("one", 0, 3, "paragraph").read(parent)


def test_elapsed_time_is_not_an_attempt_count() -> None:
    question = "Is retry_limit measured in seconds"
    fact = source("The retry_limit is an attempt count.")
    prop, conflict = explicit_proposition(question, {"s": fact})
    assert prop and prop.stance == "negative" and not conflict
    assert explicit_proposition(
        question, {"s": source("The other_limit is an attempt count.")}
    ) == (None, False)
    assert explicit_proposition(
        question, {"s": fact, "t": source("The retry_limit is measured in seconds.")}
    ) == (None, True)


def test_static_type_notation_requires_an_unshadowed_typing_import() -> None:
    module = b"import typing as tp\n"
    assert optional_equivalent("tp.Optional[str]", "str | None", module, b"")
    assert optional_equivalent("None | int", "Optional[int]", b"", b"from typing import Optional")
    for shadow in (
        b"tp = object()",
        b"str = custom",
        b"from custom import *",
        b"tp.Optional = my_type",
    ):
        assert not optional_equivalent("tp.Optional[str]", "str | None", module + shadow, b"")
    assert not optional_equivalent("tp.Optional[str]", "str | None", module, b"class str: pass")
    assert not optional_equivalent("tp.Optional[str]", "int | None", module, b"")
    assert not optional_equivalent("tp.Optional[T]", "T | None", module, b"")


def test_additional_registry_pins_preserve_original_pairs() -> None:
    assert sum(len(lib.releases) for lib in CATALOGUE) == 33
    assert all(len(lib.releases) == 2 for lib in LIBRARIES)
    assert get_release("Flask", "3.0")[1].tag == "3.0.0"


def test_directive_fields_keep_their_subject_and_exact_continuations() -> None:
    parent = source(
        "Conventions for café.\r\n\r\n.. py:function:: load_item(path)\r\n\r\n"
        "    :param path: The path to load.\r\n"
        "    :raises ReadError: If the file is damaged\r\n"
        "        and recovery fails.\r\n\r\n"
        ".. function:: save_item(path)\r\n\r\n"
        "    :raises WriteError: If the file is locked.\r\n\r\n"
        "Outside the directive.\r\n"
    )
    units = list(windows("doc", parent))
    assert [w.subject for w in units] == ["", "load_item", "load_item", "save_item", ""]
    assert units[2].read(parent).endswith("damaged\r\n        and recovery fails.\r\n")
    assert replace(units[2], subject="save_item") not in units
    q = "Which exception does load_item raise if the file is damaged"
    assert responsive(q, parent, units[2])
    assert not responsive(q, parent, units[3])
    assert not responsive(q, parent, units[1])


def test_source_code_alone_cannot_establish_a_default() -> None:
    parent = source("The counter is configured here:\n\n```py\n# The default is 9.\n```\n")
    assert not responsive("Is the default counter 9", parent, next(windows("doc", parent)))


def test_special_methods_are_distinct_predicates() -> None:
    parent = source("The default method is __repr__ for this class.")
    assert not responsive(
        "Is __str__ the default method for this class", parent, next(windows("doc", parent))
    )


def test_time_order_requires_a_statement_about_order() -> None:
    parent = source("The runner will validate the input on every run.")
    assert not responsive(
        "Does the runner validate the input after conversion",
        parent,
        next(windows("doc", parent)),
    )


def test_complete_ordered_list_includes_conditions_and_context() -> None:
    parent = source(
        "The callback accepts three arguments:\n\n"
        "1. the owner\n2. the label\n3. the payload\n\n"
        "These are positional arguments.\n\nA separate topic.\n"
    )
    units = list(windows("doc", parent))
    for part in units[:4]:
        text = part.read(parent)
        assert text.startswith("The callback") and "3. the payload" in text
        assert "These are positional" in text and "separate topic" not in text


def test_documented_consequences_stay_with_their_subject() -> None:
    from refbound.support import consequence

    question = "Why avoid storing duplicate cache records"
    assert consequence(question, "Storing duplicate cache records makes lookups slower.")
    assert not consequence(
        question, "Duplicate cache records exist. A storm causes slower lookups."
    )
    assert not consequence(question, "Logging is disabled because disk space is limited.")


def test_two_events_must_be_about_the_same_operation() -> None:
    question = "Does file upload keep running after a helper raises UploadError"
    unrelated = source("Background tasks run after a helper raises UploadError.")
    assert not responsive(question, unrelated, next(windows("doc", unrelated)))
    related = source("If a helper raises UploadError, the file upload will stop immediately.")
    assert responsive(question, related, next(windows("doc", related)))


def test_restructuredtext_example_stays_bound_to_intro_and_out_of_prose() -> None:
    parent = source(
        "Use the parser to split a record:\n\n"
        ".. code-block:: python\n\n"
        "    value = parse(record)\n\n"
        "    # The parser defaults to 8 fields.\n\n"
        "A separate paragraph.\n"
    )
    example, paragraph = windows("one", parent)
    assert example.kind == "example" and "    value = parse(record)" in example.read(parent)
    assert paragraph.read(parent) == "A separate paragraph.\n"
    assert not responsive("Does the parser default to 8 fields", parent, example)


def test_dotted_property_is_not_a_mention_of_its_parent_type() -> None:
    question = "What is the type of Client.response"
    parent = source("The response type of the Client is always text.")
    assert not responsive(question, parent, next(windows("doc", parent)))
    exact = source("The Client.response property is always set to a byte string.")
    assert responsive(question, exact, next(windows("doc", exact)))


def test_scoped_reranking_records_distinct_policy_fingerprint() -> None:
    from refbound.policy import MINILM_ANSWER_POLICY, load_policy, retrieval_fingerprint
    from refbound.ranking import RetrievalSettings
    from refbound.reranker import RerankSettings

    ranker = RerankSettings(profile="minilm-v1")
    settings = RetrievalSettings()
    active = load_policy(MINILM_ANSWER_POLICY)
    assert active.retrieval_fingerprint == retrieval_fingerprint(
        "hybrid", settings, ranker, True, contextual=True
    )
    assert active.retrieval_fingerprint != retrieval_fingerprint("hybrid", settings, ranker, True)


def test_condition_value_cannot_be_borrowed_from_an_opposing_setting() -> None:
    from refbound.support import facet_context

    parts = ("With lazy=True, when is input read", "Who releases the handle")
    context = facet_context(parts[1], parts)
    assert context == "With lazy=True, Who releases the handle"
    other = source("When using lazy=False the library releases the handle automatically.")
    assert not responsive(context, other, next(windows("doc", other)))
    same = source("When using lazy=True the application must release the handle manually.")
    assert responsive(context, same, next(windows("doc", same)))
    assert facet_context("Where is lazy=False defined", parts) == "Where is lazy=False defined"
