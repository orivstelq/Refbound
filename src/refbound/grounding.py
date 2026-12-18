"""Select short, responsive excerpts from already verified, accepted citations."""

import re
from dataclasses import dataclass

from packaging.version import Version

from refbound.generator import GenerationInput, examples
from refbound.polarity import _CHOICE, _CONDITION, _RELEASE, _status_evidence
from refbound.ranking import query_symbols, symbol_score
from refbound.signals import _NEGATION, _terms, warnings
from refbound.store import Citation

_STATUS = re.compile(
    r"(?:is|was|has) (?:the )?(?:deprecated )?(?P<name>`[\w.-]+(?:=\.\.\.)?`)"
    r"(?: argument| option| parameter| flag| shortcut)? (?:been |still )?"
    r"(?P<state>deprecated|removed|supported|usable|available|working)",
    re.I,
)
_PROCEDURE = re.compile(r"how (?:do (?:i|you)|can (?:i|you)|to) (\w+)\b", re.I)
_BLOCK = re.compile(r"\n(?:[ \t]*\n|(?=[-*] ))")
_SENTENCES = re.compile(r"(?<=\.) +(?=[A-Z])")


@dataclass(frozen=True)
class Claim:
    text: str
    citation_id: str


def _safe(text: str) -> bool:
    return 0 < len(text) <= 500 and text.replace("\n", " ").isprintable() and not warnings(text)


def _blocks(text: str) -> list[str]:
    return [" ".join(b.split()).removeprefix("* ").removeprefix("- ") for b in _BLOCK.split(text)]


def _in_scope(source: Citation) -> bool:
    """A later or unrecognized release heading cannot establish a current fact."""
    if source.reference is None:
        return False
    for heading in source.headings:
        if _CONDITION.search(heading.title) or re.search(
            r"\b(?:unreleased|upcoming|future)\b", heading.title, re.I
        ):
            return False
        title = re.sub(r"^(?:version|release)\s+", "", heading.title, flags=re.I)
        if re.fullmatch(r"v?[0-9]{1,8}", title):
            title += ".0"
        release = _RELEASE.fullmatch(title)
        if not release and re.match(r"v?\d+\.", title):
            return False
        if release and Version(release[1]) > Version(source.reference.version):
            return False
    return True


def _status_claim(name: str, deprecation: bool, sources: dict[str, Citation]) -> Claim | None:
    # Use the policy's exact-subject and ordered-transition rules for usability vs
    # removal. Deprecation is a separate question, never proof of either state.
    states = _status_evidence(list(sources.values()), name)
    choices = []
    for i, (key, source) in enumerate(sources.items()):
        if name not in source.quote or (not deprecation and i not in states):
            continue
        if not _in_scope(source) or "```" in source.quote:
            return None
        paragraphs = _blocks(source.quote)
        blocks = [b for b in paragraphs if name in b]
        if len(blocks) != 1 or not _safe(blocks[0]):
            return None
        text = blocks[0]
        # A conditional introduction can govern several subsequent bullets.
        before = paragraphs[: paragraphs.index(text)]
        if any(p.rstrip("*").endswith(":") and _CONDITION.search(p) for p in before):
            return None
        # An inline version range requires its own interpretation. Do not
        # project a time-limited statement onto the enclosing release.
        if re.search(r"\bv?\d+\.\d+", text):
            return None
        if deprecation and not re.match(
            rf"(?:The )?{re.escape(name)}(?: argument| option| parameter| flag| shortcut)? "
            r"(?:has been|was|is) (?:now )?deprecated\b",
            text,
        ):
            return None
        choices.append(Claim(text, key))
    return choices[0] if len(choices) == 1 else None


def lifecycle_answers(
    facets: tuple[str, ...], sources: dict[str, Citation]
) -> dict[str, Claim | None]:
    """Reserve explicit status questions, including unresolved ones, from free text."""
    answers = {}
    for facet in facets:
        if choice := _CHOICE.fullmatch(facet):
            answers[facet] = _status_claim(choice["name"], False, sources)
        elif status := _STATUS.fullmatch(facet):
            deprecated = status["state"].casefold() == "deprecated"
            answers[facet] = _status_claim(status["name"], deprecated, sources)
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


def _action(verb: str, label: str) -> bool:
    # "Set" is a retrieval stop word. An affirmative instruction for the
    # requested action must introduce the code, even for a verbatim selection.
    return bool(
        re.match(rf"(?:or |to |you can (?:also )?)?{re.escape(verb)}\b", label, re.I)
        and not _NEGATION.search(label)
        and not _CONDITION.search(label)
    )


def _excerpts(facet: str, source: Citation) -> list[str]:
    if not _in_scope(source):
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
            label = _blocks(option.context)[-1]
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
    for block in _blocks(source.quote.partition("```")[0]):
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
            if block.endswith(".") and any(
                _responsive(facet, sentence, package) for sentence in _SENTENCES.split(block)
            ):
                found.append(block)
    return found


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
