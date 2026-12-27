"""Source units inside verified occurrences. All offsets are absolute UTF-8 bytes."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from refbound.signals import _terms, heading_context
from refbound.store import Citation


@dataclass(frozen=True)
class Window:
    parent: str
    start: int
    end: int
    kind: str
    subject: str = ""

    def read(self, source: Citation) -> str:
        if not source.start_byte <= self.start < self.end <= source.end_byte:
            raise ValueError("window escapes its source occurrence")
        return source.quote.encode()[
            self.start - source.start_byte : self.end - source.start_byte
        ].decode()


_LIST = re.compile(rb"^\s*(?:[-*+] |\d+[.)] )")
_FENCE = re.compile(rb"^ {0,3}(`{3,}|~{3,})")
_FOLLOW = re.compile(
    rb"(?i)^\s*(?:except\b|unless\b|however\b|but\b|only\b|otherwise\b|"
    rb"this (?:means|will)|!!! (?:warning|caution)|\.\. (?:warning|caution)::)"
)
_SECTION = re.compile(rb"(?m)^\s*\|.*\|\s*$")


def _blocks(raw: bytes) -> Iterator[tuple[int, int, str]]:
    offset = start = 0
    fence = b""
    kind = "paragraph"
    for line in raw.splitlines(keepends=True):
        stop = offset + len(line)
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[:1]):
                yield start, stop, "code"
                fence = b""
                start = stop
        else:
            marker = _FENCE.match(line)
            if marker or not line.strip() or _LIST.match(line):
                if offset > start:
                    yield start, offset, kind
                start = offset if line.strip() else stop
                kind = "entry" if _LIST.match(line) else "paragraph"
                if marker:
                    fence = marker[1]
        offset = stop
    if offset > start and not fence:
        yield start, offset, kind


_DECLARATION = re.compile(
    rb"^\.\. (?:py:)?(?:function|method|classmethod|staticmethod|class|exception|attribute|data)::"
    rb"[ \t]+([A-Za-z_]\w*(?:\.\w+)*)\b"
)
_FIELDS = re.compile(rb"(?m)^ +:(?:raises?|except|returns?|rtype|param(?:eter)?)(?: [^:\n]+)?:")
_DEPENDENT = re.compile(rb"(?i)^\s*(?:this|these|those|it|they|in that case|for example)\b")


def _fields(raw: bytes, start: int, end: int) -> Iterator[tuple[int, int]]:
    """Keep continuation lines with their Sphinx field, including exception conditions."""
    boundaries = [start, *(m.start() for m in _FIELDS.finditer(raw, start, end)), end]
    for left, right in zip(boundaries, boundaries[1:], strict=False):
        if raw[left:right].strip():
            yield left, right


def windows(parent: str, source: Citation, *, sentences: bool = False) -> Iterator[Window]:
    raw = source.quote.encode()
    blocks = list(_blocks(raw))
    if len(blocks) > 256:
        return
    subject = ""
    for i, (left, right, kind) in enumerate(blocks):
        text = raw[left:right]
        if _SECTION.search(text):
            kind = "table"
        if sentences and kind == "paragraph":
            for match in re.finditer(rb"(?s).+?(?:[.!?](?=\s+[A-Z])|\Z)", text):
                yield Window(
                    parent,
                    source.start_byte + left + match.start(),
                    source.start_byte + left + match.end(),
                    "sentence",
                )
            continue
        # A Sphinx declaration governs only its indented body. Never borrow
        # the symbol of a sibling declaration or the name in an example.
        if not text.startswith((b" ", b"\t")):
            subject = ""
            if declaration := _DECLARATION.match(text):
                subject = declaration[1].decode()
                continue
        if subject and not sentences:
            if text.lstrip().startswith((b".. ", b">>>")) or kind == "code":
                continue
            for start, stop in _fields(raw, left, right):
                if stop - start <= 1800:
                    yield Window(
                        parent,
                        source.start_byte + start,
                        source.start_byte + stop,
                        "directive",
                        subject,
                    )
            continue
        # An introductory paragraph, its example and trailing restrictions
        # share one window. Never shorten an oversized block to fit a model.
        if i and kind in {"code", "entry"}:
            prev = blocks[i - 1]
            if raw[prev[0] : prev[1]].rstrip().endswith(b":"):
                left = prev[0]
        for a, b, k in blocks[i + 1 :]:
            if _FOLLOW.match(raw[a:b]) or (
                raw[left:right].rstrip().endswith(b":")
                and (k in {"code", "entry"} or raw[a:b].startswith(b"    "))
            ):
                right = b
            else:
                break
        if i and kind == "paragraph" and _DEPENDENT.match(text):
            a, b, previous_kind = blocks[i - 1]
            if previous_kind == "paragraph" and not raw[a:b].startswith(b".. "):
                left = a
        if right - left <= 1800:
            yield Window(parent, source.start_byte + left, source.start_byte + right, kind)


def terms(text: str) -> frozenset[str]:
    text = re.sub(r"(?i)\bnon-", "non", text)
    text = re.sub(r"(?i)\bexecut(?:ed?|ing|ion|es)\b|\brunn?ing\b", "run", text)
    text = re.sub(r"(?i)\b(?:helper|utility)\b", "helper", text)
    text = re.sub(r"(?i)\b(?:errors?|exceptions?|raises?|raised|raising)\b", "exception", text)
    text = re.sub(r"(?i)\b(?:returns?|returning|returned)\b", "return", text)
    return _terms(text)


def shortlist(facet: str, sources: dict[str, Citation], *, sentences: bool = False) -> list[Window]:
    wanted = terms(facet)
    proposals = []
    for parent, source in sources.items():
        scored = []
        context = terms(heading_context(source))
        for w in windows(parent, source, sentences=sentences):
            text = w.read(source)
            matches = terms(text + " " + w.subject) & wanted
            if not matches or len(text.strip()) < 14:
                continue
            score = len(matches) + 0.25 * len((context - matches) & wanted)
            if re.search(r"(?i)\b(?:mutually exclusive|forbidden|cannot both)\b", text):
                score += 2
            scored.append((score, w))
        proposals.extend(sorted(scored, key=lambda p: -p[0])[:3])
    return [w for _, w in sorted(proposals, key=lambda p: -p[0])[:12]]


def callable_name(facet: str, source: Citation) -> str | None:
    """Find the declared call in a contrastive method lookup, never execute it."""
    if not re.match(r"(?i)^(?:what|which)\b.*\b(?:method|function|call)\b", facet):
        return None
    wanted, sep, negative = facet.casefold().partition("rather than")
    if not sep:
        return None
    excluded = terms(negative) - terms(wanted)
    if not excluded:
        return None
    topic = terms(heading_context(source)) & terms(wanted) - terms("function method call python")
    if not topic:
        return None
    # Inline links may split the visible qualified name. Only join literal
    # anchor labels. Require a real call expression in a fenced Python sample
    # or a method signature in an inline code element.
    found = set()
    for match in re.finditer(
        r"(?s)```(?:py|python)\s*\n(.+?)\n```|<code[^>]*>(.*?)</code>", source.quote
    ):
        text = match[1] or re.sub(r'</?a(?: href="[^"\n]*")?>', "", match[2])
        for name in re.findall(r"(?<![.\w])([a-zA-Z_]\w*(?:\.\w+)+)\(", text):
            if all(t in name.casefold() for t in topic) and not any(
                t in name.casefold() for t in excluded
            ):
                if match[1] and len(terms(text) & terms(wanted)) < 2:
                    continue
                found.add(name)
    return next(iter(found)) if len(found) == 1 else None
