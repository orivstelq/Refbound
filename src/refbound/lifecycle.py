"""Resolve explicit lifecycle statements before a ranked prefix becomes evidence."""

import re
from dataclasses import dataclass, replace

from packaging.version import Version

from refbound.polarity import _CHOICE, _CONDITION, _RELEASE, _status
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
_CONTINUATION = re.compile(
    r"^(?:it\b|this\b|that\b|however\b|but\b|except\b|unless\b|only\b|in .+ mode\b)", re.I
)
_EXCEPTION = re.compile(
    r"(?P<base>.+ removed\.) It (?:is )?still (?:works?|available|usable|supported) "
    r"(?:only )?(?:in [\w -]+ mode|(?:when|if) [^.]+)\.",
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
    release: Version | None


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


def _releases(source: Citation) -> list[Version] | None:
    """An undated page is distinct from a future or ambiguous release."""
    if source.reference is None or source.citation_status != "verified":
        return None
    versions = []
    for heading in source.headings:
        if _CONDITION.search(heading.title) or re.search(
            r"\b(?:unreleased|upcoming|future)\b", heading.title, re.I
        ):
            return None
        title = re.sub(r"^(?:version|release)\s+", "", heading.title, flags=re.I)
        if re.fullmatch(r"v?[0-9]{1,8}", title):
            title += ".0"
        if release := _RELEASE.fullmatch(title):
            version = Version(release[1])
            if version > Version(source.reference.version):
                return None
            versions.append(version)
        elif re.match(r"v?\d+\.", title):
            return None
    return versions


def in_scope(source: Citation) -> bool:
    return _releases(source) is not None


def _notice(source: Citation, name: str) -> _Notice | None:
    if name not in source.quote:
        return None
    paragraphs = blocks(source.quote)
    mentions = [i for i, text in enumerate(paragraphs) if name in text]
    if not mentions:
        return None
    pos = mentions[0]
    text = paragraphs[pos]
    # A paragraph break must not sever a qualification from its subject.
    for following in paragraphs[pos + 1 :]:
        if not _CONTINUATION.match(following):
            break
        text += " " + following
    state = _status(replace(source, quote=text), name)
    if exception := _EXCEPTION.fullmatch(text):
        if _status(replace(source, quote=exception["base"]), name) == "removed":
            state = "conditional"
    if state is None and re.match(
        rf"(?:The )?{re.escape(name)}(?: argument| option| parameter| flag| shortcut)? "
        r"(?:has been|was|is) (?:now )?deprecated\b",
        text,
    ):
        state = "deprecated"
    if state is None:
        return None
    releases = _releases(source)
    if (
        len(mentions) != 1
        or releases is None
        or len(releases) > 1
        or "```" in source.quote
        or len(text) > 500
        or not text.isprintable()
        or warnings(text)
        or re.search(r"\bv?\d+\.\d+", text)
        or any(p.rstrip("*").endswith(":") and _CONDITION.search(p) for p in paragraphs[:pos])
    ):
        state = "ambiguous"
    return _Notice(text, state, releases[0] if releases else None)


def current_status(
    question: StatusQuestion, sources: dict[str, Citation]
) -> tuple[str, str] | None:
    """Return one applicable statement of the exact subject and its source ID."""
    notices: dict[str, _Notice] = {}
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
        notices[key] = notice
    if not notices:
        return None
    if len(notices) > 1:
        # Only ordered entries from the same history can supersede one another.
        dates = [n.release for n in notices.values() if n.release is not None]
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
    if question.deprecation:
        if not re.search(r"\bdeprecated\b", notice.text):
            return None
    elif notice.state == "deprecated":
        return None
    return key, notice.text
