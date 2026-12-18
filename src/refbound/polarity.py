"""Opt-in refinements for already quality-gated evidence. No model or index I/O."""

import re
from dataclasses import replace

from packaging.version import Version

from refbound.signals import (
    _NEGATION,
    _SENTENCE,
    CandidateSignals,
    _terms,
    heading_context,
)
from refbound.store import Citation

_CHOICE = re.compile(
    r"is (?:the )?(?:deprecated )?(?P<name>`[\w.-]+`)(?: argument| option| parameter| flag)? "
    r"(?P<choice>(?:still )?(?:usable|available|supported|working) or "
    r"(?:(?:has it been|was it|is it) )?removed)",
    re.I,
)
_RELEASE = re.compile(r"^v?(\d{1,8}(?:\.\d{1,8}){1,3})(?:\s+\([^)]+\))?$", re.ASCII)
_CONDITION = re.compile(r"\b(?:if|unless|except|only|when|otherwise|depending|may|might)\b", re.I)


def _incidental(sentence: str, terms: frozenset[str], package: str) -> bool:
    # Splitting on every comma would hide exceptions and same-subject contrasts.
    before, sep, after = sentence.partition(", ")
    if not sep or _NEGATION.search(before) or _CONDITION.search(before):
        return False
    if len(_NEGATION.findall(after)) != 1:
        return False
    # A supporting explanation may mention a failure of a different subject.
    if re.match(r"(?:meaning (?:that )?|because |so )(?:if )?(?:a|an|the) [\w-]+ ", after, re.I):
        return (
            " not " in after.casefold()
            and not (_terms(after) & terms)
            and not re.search(r"\b(?:except|unless|only|instead|disabled?|ignored?)\b", after, re.I)
        )
    comparison = re.match(r"(?:while|whereas) ([A-Z][\w-]*) has no\b", after)
    return bool(
        comparison
        and before.split(" ", 1)[0].casefold() == package
        and comparison[1].casefold() != package
        and not (_terms(comparison[1]) & terms)
    )


def _affirmative_coverage(source: Citation, facet: str) -> float | None:
    """A veto stands unless *every* relevant negation belongs to another clause."""
    terms = _terms(facet)
    if not terms or source.reference is None or _NEGATION.search(facet):
        return None
    if _NEGATION.search(heading_context(source)):
        return None
    best = 0
    for sentence in _SENTENCE.split(source.quote):
        if _NEGATION.search(sentence):
            if len(_terms(sentence) & terms) < (len(terms) + 1) // 2:
                continue
            sentence = " ".join(sentence.split())
            if not _incidental(sentence, terms, source.reference.package):
                return None
            sentence = sentence.partition(", ")[0]
        # Terms borrowed from the other subject cannot establish support.
        best = max(best, len(_terms(sentence) & terms))
    return best / len(terms)


def _status(source: Citation, name: str) -> str | None:
    """Recognize an explicit state of the exact subject, never its replacement."""
    # Keep continuations and qualifications with their paragraph or list item.
    blocks = re.split(r"\n(?:[ \t]*\n|(?=[-*] ))", source.quote)
    mentions = [" ".join(block.split()) for block in blocks if name in block]
    if not mentions:
        return None
    if len(mentions) != 1:
        return "ambiguous"
    return statement_status(mentions[0].lstrip(" -*"), name)


def statement_status(line: str, name: str) -> str | None:
    """Classify a single statement with its qualifications still attached."""
    subject = rf"(?:The )?(?:deprecated )?{re.escape(name)}(?: argument| option| parameter| flag)? "
    if _CONDITION.search(line):
        return "ambiguous"
    if (match := re.match(subject, line)) and line.count("`") == 2:
        predicate = line[match.end() :]
        if re.fullmatch(r"(?:has (?:now )?been|was|is) (?:now )?removed\.?", predicate):
            return "removed"
        # Deprecation alone says nothing about continued usability. A future
        # removal is compatible with an explicit present-tense statement.
        if not _NEGATION.search(predicate.replace("will be removed", "")) and re.search(
            r"(?:^|\. It )(?:is |will )?still (?:continue to )?"
            r"(?:works?|usable|supported|available)\b",
            predicate,
        ):
            return "usable"
    if _NEGATION.search(line) or re.search(
        r"\b(?:usable|still|supported|works?|available|restored)\b", line
    ):
        return "ambiguous"
    return None


def _status_evidence(sources: list[Citation], name: str) -> dict[int, str]:
    states: dict[int, str] = {}
    versions: dict[int, Version] = {}
    for i, source in enumerate(sources):
        state = _status(source, name)
        if not state:
            continue
        if state == "ambiguous" or source.reference is None:
            return {}
        states[i] = state
        for heading in source.headings:
            if match := _RELEASE.fullmatch(heading.title):
                version = Version(match[1])
                if i in versions or version > Version(source.reference.version):
                    return {}
                versions[i] = version
    if len(set(states.values())) < 2:
        return states
    # Only an ordered transition in the same release history resolves disagreement.
    if len({sources[i].source_path for i in states}) != 1 or len(versions) != len(states):
        return {}
    latest = max(versions.values())
    current = {i: state for i, state in states.items() if versions[i] == latest}
    return current if set(current.values()) == {"removed"} else {}


def scoped_polarity(
    rows: list[CandidateSignals], facets: tuple[str, ...], citations: dict[str, Citation]
) -> list[CandidateSignals]:
    sources = [citations[row.candidate_id] for row in rows]
    result = rows.copy()
    for index, facet in enumerate(facets):
        choice = _CHOICE.fullmatch(facet)
        if choice:
            # The alternatives describe mutually exclusive answers. Require the
            # subject and a directly attested alternative, not words from both.
            states = _status_evidence(sources, choice["name"])
            subject = _terms(facet[: choice.start("choice")])
            for i, source in enumerate(sources):
                coverage = 0.0
                if i in states and subject:
                    coverage = len(subject & _terms(source.quote)) / len(subject)
                result[i] = _facet(result[i], index, coverage)
        else:
            # Prefer an unqualified, fully matching passage over mixed context.
            clean = any(r.coverage[index] == 1 and not r.polarity_conflicts[index] for r in rows)
            for i, row in enumerate(rows):
                if row.polarity_conflicts[index]:
                    score = _affirmative_coverage(sources[i], facet)
                    if score is not None:
                        result[i] = _facet(result[i], index, 0.0 if clean else score)
    return result


def _facet(row: CandidateSignals, index: int, coverage: float) -> CandidateSignals:
    return replace(
        row,
        coverage=(*row.coverage[:index], coverage, *row.coverage[index + 1 :]),
        polarity_conflicts=(
            *row.polarity_conflicts[:index],
            False,
            *row.polarity_conflicts[index + 1 :],
        ),
    )
