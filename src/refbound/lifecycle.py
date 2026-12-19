"""Resolve explicit lifecycle statements before a ranked prefix becomes evidence."""

import re
from dataclasses import dataclass
from typing import Literal

from packaging.version import Version

from refbound.markdown import inline_text, notice_blocks
from refbound.polarity import _CHOICE, _CONDITION, statement_status
from refbound.signals import warnings
from refbound.store import Citation

_SUBJECT = (
    r"(?:the )?(?:deprecated )?(?P<name>`[\w.-]+(?:=\.\.\.)?`|[\w.-]+)"
    r"(?: argument| option| parameter| flag| shortcut)?"
)
_STATUS = re.compile(
    rf"(?:is|was|has|does) {_SUBJECT} (?:been |still )?"
    r"(?P<state>deprecated|removed|supported|usable|available|working|work)",
    re.I,
)
_USE = re.compile(rf"can (?:i|we) (?:still )?use {_SUBJECT}", re.I)
_BLOCK = re.compile(r"\n(?:[ \t]*\n|(?=[-*] ))")
_NUMBER = r"\d{1,8}(?:\.\d{1,8}){0,3}"
_RELEASE_NUMBER = (
    r"(?:(?:(?:breaking )?changes|release notes|what['’]s new|updates|new(?: features)?|"
    r"fixes|removals|deprecations|added|removed|fixed) (?:in|for|as of) )?"
    r"(?:(?:version|release) )?"
    rf"(?P<bracket>\[)?v?(?P<number>{_NUMBER})(?(bracket)\])"
)
_VERSION_LIKE = re.compile(
    r"(?<![\w/])v?\d+\.\d+|\b(?:version|release|in|for|from|to|or|until|since) \[?v?\d|"
    r"^\[?v?\d",
    re.I,
)
# A publication statement can qualify its time or destination. Do not
# extend this to feature words such as "pending" or "future".
_PUBLICATION_STATUS = (
    r"(?:unreleased|unpublished|(?:not (?:yet )?|to be )"
    r"(?:released|published|shipped|available)(?: yet)?|"
    r"yet to be released)"
    r"(?: (?:as of|until|since|on|to|for) .+)?"
)
_PLAN = (
    rf"(?:{_PUBLICATION_STATUS}|upcoming|forthcoming|future|planned|proposed|pending|"
    r"next|coming soon|(?:in|under) development|(?:work )?in progress|roadmap)"
)
_UNRELEASED = (
    rf"(?:(?:(?:release|version) )?v?{_NUMBER} )?"
    rf"(?:(?:(?:breaking )?changes|release notes|release|version) (?:in |for )?(?:the )?)?{_PLAN}"
    r"(?: (?:release notes|releases?|versions?|builds?|changes|work|features))?"
    rf"(?: (?:(?:in|for) )?(?:(?:version|release) )?v?{_NUMBER})?"
)
_UNDATED = (
    r"(?:(?:version|release|target) )?(?:(?:date|status) )?"
    r"(?:TBD|TBA|unknown|unclear|undated|unspecified)"
)
_AMBIGUOUS_LABELS = frozenset({"pending", "future", "next"})
# A suffix is an annotation only after a complete declaration. Punctuation
# within a feature title never promotes a fragment to a release label.
_DECLARATION = re.compile(
    rf"(?:(?P<plan>{_UNRELEASED}|\[{_PLAN}\])|(?P<undated>{_UNDATED})|"
    rf"{_RELEASE_NUMBER}|release notes|change[ -]?log|releases?|version)"
    r"(?P<annotation>(?: *[:;,–—]| [\[(]| [/-] ).*)?",
    re.I,
)
_ANNOTATION_BOUNDARY = re.compile(r"[\[\]():,;–—]| [/-] ")
_HISTORY = re.compile(
    r"\b(?:change[ -]?log|changes|history|releases?|release notes|what['’]s new|"
    r"version|milestone|tbd|tba)\b",
    re.I,
)
_QUALIFICATION = re.compile(
    r"^(?:only|if|when)\b|\b(?:it|this|that|however|but|except\w*|unless|still|mode|compatibility|"
    r"available|usable|works?|supported|instead|remains?|restriction|caveat|otherwise|"
    r"option|argument|parameter|flag|continue|legacy|applies|enabled|disabled)\b",
    re.I,
)
_EXCEPTION = re.compile(
    r"(?P<base>.+ removed\.) (?:(?:exception|note|caveat|compatibility(?: note)?)\s*:\s*)?"
    r"(?:(?:It|(?P<subject>`[^`]+`)) (?:(?:is )?still |remains? )"
    r"(?:works?|available|usable|supported) "
    r"(?:only )?(?:in [\w -]+ mode|(?:when|if) [^.]+)|"
    r"[\w-]+ mode still (?:supports|allows) it|"
    r"in [\w-]+ mode,? it (?:is )?still (?:works?|available|usable|supported))\.",
    re.I,
)


@dataclass(frozen=True)
class StatusQuestion:
    name: str
    deprecation: bool


@dataclass(frozen=True)
class _Notice:
    text: str
    state: str
    release: Version | Literal["unresolved"] | None


def status_question(facet: str) -> StatusQuestion | None:
    if choice := _CHOICE.fullmatch(facet):
        return StatusQuestion(choice["name"], False)
    if status := _STATUS.fullmatch(facet) or _USE.fullmatch(facet):
        name = status["name"].strip("`")
        state = status.groupdict().get("state", "")
        return StatusQuestion(f"`{name}`", state.casefold() == "deprecated")
    return None


def blocks(text: str) -> list[str]:
    lines = _BLOCK.split(text.replace("\r\n", "\n"))
    return [" ".join(b.split()).removeprefix("* ").removeprefix("- ") for b in lines if b.strip()]


_ReleaseContext = Version | Literal["excluded", "unresolved", "ambiguous"] | None


def _heading_code(literal: str) -> str:
    # Preserve a formatted version. Every other code span is one opaque
    # object, even when its contents contain backticks or punctuation.
    return literal if re.fullmatch(rf"v?{_NUMBER}", literal, re.I) else "\ufffc"


def _heading_context(title: str) -> _ReleaseContext:
    """Return None for a feature heading, which leaves the enclosing release in force."""
    title = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", title, flags=re.I)
    declaration = _DECLARATION.fullmatch(title)
    if declaration is None:
        return "ambiguous" if _VERSION_LIKE.search(title) else None
    if plan := declaration["plan"]:
        if plan.casefold() in _AMBIGUOUS_LABELS and declaration["annotation"]:
            return "ambiguous"
        return "excluded"
    annotation = declaration["annotation"] or ""
    undated = bool(declaration["undated"])
    labels = [part.strip() for part in _ANNOTATION_BOUNDARY.split(annotation) if part.strip()]
    for label in labels:
        if re.fullmatch(_UNRELEASED, label, re.I):
            # A lone status can qualify a release. Within a list, a generic
            # adjective can also be an API state, so it cannot discard evidence.
            if len(labels) > 1 and label.casefold() in _AMBIGUOUS_LABELS:
                return "ambiguous"
            return "excluded"
        if re.fullmatch(_UNDATED, label, re.I):
            undated = True
    if _VERSION_LIKE.search(annotation) or re.fullmatch(r" *[-–—/,] *v?\d+", annotation, re.I):
        return "ambiguous"
    if undated:
        return "unresolved"
    return Version(declaration["number"]) if declaration["number"] else None


def release_context(source: Citation) -> _ReleaseContext:
    """None denotes ordinary snapshot documentation, never an undated release entry."""
    if source.reference is None or source.citation_status != "verified":
        return "ambiguous"
    # Each citation has its own root-to-leaf path. A numbered heading can
    # refine another number, but cannot reopen an explicitly unreleased subtree.
    context: _ReleaseContext = None
    if _HISTORY.search(source.source_path.replace("_", " ")):
        context = "unresolved"
    pin = Version(source.reference.version)
    for heading in source.headings:
        title = inline_text(heading.title, code=_heading_code)
        if title is None:
            return "ambiguous"
        status = _heading_context(title)
        if status == "excluded":
            return "excluded"
        # The month in a release date is not a conditional "may".
        if _CONDITION.search(re.sub(r"\bMay (?=\d{4}\b)", "", title)):
            return "ambiguous"
        if isinstance(status, Version):
            context = "excluded" if status > pin else status
        elif status is not None:
            context = status
        elif context is None and _HISTORY.search(title):
            context = "unresolved"
    return context


def in_scope(source: Citation) -> bool:
    return release_context(source) not in ("excluded", "unresolved", "ambiguous")


def _qualified_text(paragraphs: list[str], pos: int, name: str) -> str | None:
    """Check the whole bounded notice, including labels and nested list items."""
    text = paragraphs[pos]
    for index, following in enumerate(paragraphs[pos + 1 :], pos + 1):
        # A separate API entry names its own subject. Other dependent items
        # cannot safely be attached across an intervening change of subject.
        if name not in following and re.match(
            r"(?:The )?(?:deprecated )?`[^`]+` (?:argument|option|parameter|flag) ", following
        ):
            continue
        adjacent = index == pos + 1
        if (
            name in following
            or _QUALIFICATION.search(following)
            or (adjacent and re.match(r"^[^.:]{1,48}:", following))
        ):
            if not adjacent and not text.endswith(":"):
                return None
            text += " " + following
    return text


def _notice(source: Citation, name: str) -> _Notice | None:
    if name not in source.quote:
        return None
    release = release_context(source)
    if release == "excluded":
        return None
    paragraphs = notice_blocks(source.quote)
    if paragraphs is None:
        return _Notice("", "ambiguous", None)
    mentions = [i for i, text in enumerate(paragraphs) if name in text]
    if not mentions:
        return None
    pos = mentions[0]
    text = _qualified_text(paragraphs, pos, name)
    if text is None:
        return _Notice("", "ambiguous", None)
    state = statement_status(text, name)
    if exception := _EXCEPTION.fullmatch(text):
        if (
            exception["subject"] in (None, name)
            and statement_status(exception["base"], name) == "removed"
        ):
            state = "conditional"
    if state is None and re.match(
        rf"(?:The )?{re.escape(name)}(?: argument| option| parameter| flag| shortcut)? "
        r"(?:has been|was|is) (?:now )?deprecated\b",
        text,
    ):
        state = "deprecated"
    if state is None:
        return None
    if (
        (len(mentions) != 1 and state != "conditional")
        or release == "ambiguous"
        or len(text) > 500
        or not text.isprintable()
        or warnings(text)
        or re.search(r"\bv?\d+\.\d+", text)
        or any(p.rstrip("*").endswith(":") and _CONDITION.search(p) for p in paragraphs[:pos])
    ):
        state = "ambiguous"
    return _Notice(text, state, None if release == "ambiguous" else release)


def current_status(
    question: StatusQuestion, sources: dict[str, Citation]
) -> tuple[str, str] | None:
    """Return one applicable statement of the exact subject and its source ID."""
    notices: dict[str, _Notice] = {}
    undated: list[_Notice] = []
    for key, source in sources.items():
        notice = _notice(source, question.name)
        # An older 'name=...' shortcut cannot establish current deprecation
        # when the keyword itself was removed. Never substitute a similar name.
        if notice is None and question.name.endswith("=...`"):
            keyword = question.name.removesuffix("=...`") + "`"
            removal = _notice(source, keyword)
            if removal and removal.state == "removed":
                return None
        if notice is None:
            continue
        if notice.state == "ambiguous":
            return None
        if notice.release == "unresolved":
            undated.append(notice)
            continue
        notices[key] = notice
    if not notices:
        return None
    if len(notices) > 1:
        # Only ordered entries from the same history can supersede one another.
        dates = [n.release for n in notices.values() if isinstance(n.release, Version)]
        if len(dates) != len(notices) or len({sources[k].source_path for k in notices}) != 1:
            return None
        latest = max(dates)
        current = [k for k, n in notices.items() if n.release == latest]
        if len(current) != 1:
            return None
        key = current[0]
        if notices[key].state != "removed" and any(n.state == "removed" for n in notices.values()):
            return None
    else:
        key = next(iter(notices))
    notice = notices[key]
    # An explicit statement at the pin establishes the status independently.
    # Do not carry an older state forward past an unplaced change to that state.
    if undated:
        ref = sources[key].reference
        assert ref is not None
        if notice.release != Version(ref.version) and any(
            other.state != notice.state or other.text != notice.text for other in undated
        ):
            return None
    if question.deprecation:
        if not re.search(r"\bdeprecated\b", notice.text):
            return None
    elif notice.state == "deprecated":
        return None
    return key, notice.text
