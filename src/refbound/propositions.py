"""Recognize complete, explicit propositions in verified source paragraphs."""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from refbound.lifecycle import blocks, current_status, in_scope, status_question
from refbound.markdown import inline_text
from refbound.signals import warnings
from refbound.store import Citation

Stance = Literal["affirmative", "negative", "refutation"]
_ATOM = r"(?:`[\w.-]+`|[\w.-]+)"
_POLAR = re.compile(r"(?P<aux>does|do|can|is|are) (?P<body>.+)", re.I)
_USE = re.compile(
    r"how (?:do (?:i|we|you)|can (?:i|we|you)|to) (?:use|pass|set|enable|select|supply) "
    r"(?:the )?(?P<name>`[\w.-]+`)(?: argument| parameter| option| flag)?",
    re.I,
)
_REMOVAL = re.compile(r" (?:has (?:now )?been|was|is) (?:now )?removed[.!]?(?: |$)", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_AMBIGUOUS = re.compile(r"\b(?:except|only|otherwise|depending|may|might)\b", re.I)
_NEGATIVE = {"not", "never"}
_MODALS = {"can", "cannot", "must", "should", "may", "could", "will", "would"}
_COPULA = {"is", "are"}


@dataclass(frozen=True)
class Proposition:
    source_id: str
    text: str
    stance: Stance


def _words(text: str) -> list[str]:
    # Keep labels intact (including dotted names) and preserve word order.
    text = re.sub(
        r"\b(can|does|do|is|are)n['’]t\b", r"\1 not", text.strip().rstrip(".?!"), flags=re.I
    )
    words = re.findall(_ATOM, text, flags=re.UNICODE)
    return [
        word.strip("`").casefold() for word in words if word.casefold() not in {"a", "an", "the"}
    ]


def _verb(form: str, base: str) -> bool:
    return form in {base, base + "s", base + "es"} or (
        base.endswith("y") and form == base[:-1] + "ies"
    )


def _polarity(aux: str, body: str, statement: str) -> bool | None:
    """Match the same ordered proposition with a substituted auxiliary or negator."""
    query, source = _words(body), _words(statement)
    if (
        len(query) < 2
        or len(source) < 2
        or set(query) & _NEGATIVE
        or _AMBIGUOUS.search(statement)
        or re.search(r"[,;:!?()\[\]\n]|\b(?:and|or|but|because)\b", statement.rstrip(".!?"))
    ):
        return None
    # Subject boundaries must agree in the question and the statement. Do
    # not infer answers from unordered tokens or borrow terms across clauses.
    matches = set()
    for i in range(1, min(len(query), len(source))):
        if query[:i] != source[:i]:
            break
        rest = source[i:]
        asserted = rest[0]
        if aux in _COPULA:
            if asserted != aux:
                continue
            predicate = rest[1:]
            # Same scalar property and unit, different explicit value.
            # Never infer a negative from a value found under another subject.
            if (
                predicate
                and _NUMBER.fullmatch(predicate[0])
                and _NUMBER.fullmatch(query[i])
                and predicate[1:] == query[i + 1 :]
                and set(predicate[1:]).isdisjoint(_NEGATIVE)
            ):
                matches.add(Decimal(predicate[0]) == Decimal(query[i]))
                continue
        elif aux == "can":
            if asserted not in {"can", "cannot"}:
                continue
            predicate = rest[1:]
        elif asserted in {"does", "do"}:
            predicate = rest[1:]
            if not predicate or predicate[0] not in _NEGATIVE:
                continue
        elif rest[:2] == ["no", "longer"]:
            if len(rest) >= 3 and _verb(rest[2], query[i]) and rest[3:] == query[i + 1 :]:
                matches.add(False)
            continue
        elif asserted not in _COPULA | _MODALS | _NEGATIVE and _verb(asserted, query[i]):
            if rest[1:] == query[i + 1 :]:
                matches.add(True)
            continue
        else:
            continue
        denied = asserted == "cannot" or bool(predicate and predicate[0] in _NEGATIVE)
        if predicate and predicate[0] in _NEGATIVE:
            predicate = predicate[1:]
        if predicate == query[i:]:
            matches.add(not denied)
    return next(iter(matches)) if len(matches) == 1 else None


def lifecycle_intent(facet: str) -> bool:
    return status_question(facet) is not None or _USE.fullmatch(facet) is not None


def explicit_proposition(
    facet: str, sources: dict[str, Citation]
) -> tuple[Proposition | None, bool]:
    """Return an applicable statement and whether exact propositions conflict."""
    use = _USE.fullmatch(facet)
    status = status_question(facet)
    if use:
        status = status_question(f"Can I use {use['name']}")
    if status is not None:
        result = current_status(status, sources)
        if not result:
            return None, False
        key, text = result
        if _REMOVAL.search(text) and not status.deprecation:
            return Proposition(key, text, "refutation" if use else "negative"), False
        return (None if use else Proposition(key, text, "affirmative")), False
    polar = _POLAR.fullmatch(facet)
    if polar is None:
        return None, False
    matches: dict[bool, Proposition] = {}
    for key, source in sources.items():
        if not in_scope(source) or warnings(source.quote):
            continue
        for part in blocks(source.quote.partition("```")[0]):
            if len(part) > 500 or not part.isprintable():
                continue
            statement = inline_text(part)
            if (
                statement is not None
                and (asserted := _polarity(polar["aux"].casefold(), polar["body"], statement))
                is not None
            ):
                matches.setdefault(
                    asserted, Proposition(key, part, "affirmative" if asserted else "negative")
                )
    return (next(iter(matches.values())), False) if len(matches) == 1 else (None, bool(matches))
