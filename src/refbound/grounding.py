"""Select short, responsive excerpts from already verified, accepted citations."""

import re
from dataclasses import dataclass

from refbound.generator import GenerationInput, examples
from refbound.lifecycle import blocks, current_status, in_scope, status_question
from refbound.markdown import inline_text
from refbound.polarity import _CONDITION
from refbound.ranking import query_symbols, symbol_score
from refbound.signals import _NEGATION, _terms, warnings
from refbound.store import Citation

_PROCEDURE = re.compile(r"how (?:do (?:i|you)|can (?:i|you)|to) (\w+)\b", re.I)
_SENTENCES = re.compile(r"(?<=\.) +(?=[A-Z])")
_RATIONALE = re.compile(r"\b(?:why|(?:reason|rationale)(?: (?:for|behind|why|that))?)\b", re.I)
_CAUSE = re.compile(
    r"\b(?:because|due to|so that|in order to|to (?:prevent|avoid|ensure|reduce|allow))\s+",
    re.I,
)
_CLAUSE = re.compile(
    r"[,;:!?]|\.\s+|\b(?:and|but|while|whereas|although|yet|which|however)\b", re.I
)


@dataclass(frozen=True)
class Claim:
    text: str
    citation_id: str


def _safe(text: str) -> bool:
    return 0 < len(text) <= 500 and text.replace("\n", " ").isprintable() and not warnings(text)


def lifecycle_answers(
    facets: tuple[str, ...], sources: dict[str, Citation]
) -> dict[str, Claim | None]:
    """Reserve explicit status questions, including unresolved ones, from free text."""
    answers: dict[str, Claim | None] = {}
    for facet in facets:
        if status := status_question(facet):
            result = current_status(status, sources)
            answers[facet] = Claim(result[1], result[0]) if result else None
    return answers


def _responsive(facet: str, text: str, package: str) -> bool:
    # Do not assemble a match from disconnected mentions in a passage. Require
    # explicit identifiers even when the lexical signal drops or folds a word.
    terms = _terms(re.sub(r"^how long\b", "", facet, flags=re.I))
    words = _terms(text) | _terms(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text))
    symbols = query_symbols(facet, None)
    return bool(terms and terms <= words) and all(
        name.casefold() == package or symbol_score(text, frozenset({name})) for name in symbols
    )


def _answers_prose(facet: str, block: str, package: str) -> bool:
    why = _RATIONALE.search(facet)
    if not why:
        return any(_responsive(facet, sentence, package) for sentence in _SENTENCES.split(block))

    # Test the proposition directly governed by the causal phrase. Neither
    # another clause's subject nor a link destination supplies that subject.
    text = inline_text(block)
    if text is None:
        return False
    subject = facet[why.end() :].strip()
    sentences = _SENTENCES.split(text)
    for i, sentence in enumerate(sentences):
        cause = _CAUSE.search(sentence)
        if not cause or not _terms(sentence[cause.end() :]):
            continue
        assertion = sentence[: cause.start()].rstrip(" ,")
        if i and assertion.casefold() in {"this is", "that is", "this", "it is"}:
            assertion = sentences[i - 1]
        clause = _CLAUSE.split(assertion)[-1].strip()
        if bool(_NEGATION.search(clause)) != bool(_NEGATION.search(subject)):
            continue
        if _responsive(subject, clause, package):
            return True
    return False


def _excerpt_text(facet: str, block: str, package: str) -> str:
    # An independent explanation for another subject should not appear as
    # the explanation for the requested value. Keep possible qualifications.
    parts = re.split(r", and |; ", block, maxsplit=1, flags=re.I)
    if len(parts) == 2 and not _CONDITION.search(block):
        fact, other = parts
        if (
            _responsive(facet, fact, package)
            and _CAUSE.search(other)
            and re.match(r"(?:the )?[\w-]+ (?:is|are|was|were) ", other, re.I)
            and not re.search(r"\b(?:it|this|that|they|these|those)\b", other, re.I)
            and not _terms(facet).intersection(_terms(other))
        ):
            return fact
    return block


def _action(verb: str, label: str) -> bool:
    # "Set" is a retrieval stop word. An affirmative instruction for the
    # requested action must introduce the code, even for a verbatim selection.
    return bool(
        re.match(rf"(?:or |to |you can (?:also )?)?{re.escape(verb)}\b", label, re.I)
        and not _NEGATION.search(label)
        and not _CONDITION.search(label)
    )


def _excerpts(facet: str, source: Citation) -> list[str]:
    if not in_scope(source):
        return []
    assert source.reference is not None
    package = source.reference.package
    procedure = _PROCEDURE.match(facet)
    choices = examples(GenerationInput((facet,), {"S1": source.quote}))
    found = []
    if procedure and choices:
        for option in choices:
            if _CONDITION.search(option.context) or _NEGATION.search(option.context):
                continue
            labels = blocks(option.context)
            label = labels[-1] if labels else ""
            if _action(procedure[1], label) and _responsive(facet, label, package):
                found.append(option.code)
            elif all("  #" in line and not line[0].isspace() for line in option.code.splitlines()):
                # A block may list independent alternatives with their own labels.
                for line in option.code.splitlines():
                    comment = line.partition("  #")[2].strip()
                    if _action(procedure[1], comment) and _responsive(facet, line, package):
                        found.append(line)
        return found

    # Do not lift a sentence from inside a code block or cut off a qualification.
    for block in blocks(source.quote.partition("```")[0]):
        if procedure and not _CONDITION.search(block):
            # A paragraph can give separate instructions for opposite actions.
            for sentence in _SENTENCES.split(block):
                if (
                    sentence.endswith(".")
                    and _action(procedure[1], sentence)
                    and _responsive(facet, sentence, package)
                ):
                    found.append(sentence)
        elif not procedure:
            if block.endswith(":") and not _CONDITION.search(block):
                # Omit an unfinished introduction to a following example.
                statement, end, _ = block.rpartition(". ")
                block = statement + end.rstrip()
            if block.endswith(".") and _answers_prose(facet, block, package):
                found.append(_excerpt_text(facet, block, package))
    return found


def missing_rationale(facet: str, sources: dict[str, Citation]) -> bool:
    return bool(_RATIONALE.search(facet)) and not any(
        _excerpts(facet, source) for source in sources.values()
    )


def grounded_claim(
    facet: str, proposals: tuple[Claim, ...], sources: dict[str, Citation]
) -> Claim | None:
    """A proposal can select a responsive excerpt, never extend its assertions."""
    matches = []
    for key in dict.fromkeys(p.citation_id for p in proposals):
        for text in _excerpts(facet, sources[key]):
            if _safe(text):
                matches.append(Claim(text, key))
    if len(matches) == 1:
        return matches[0]
    return next((claim for claim in proposals if claim in matches), None)
