"""Prepare bounded Markdown occurrences using source line maps."""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from hashlib import sha256

from markdown_it import MarkdownIt
from markdown_it.token import Token

from refbound.inputs import Limits, RefboundError

_LINE_ENDING = re.compile(rb"\r\n?|\n")
_RST_ADORNMENT = frozenset("=-~`^\"'+_*:#<>.")


@dataclass(frozen=True)
class Heading:
    level: int
    title: str
    line: int
    parent: int | None


@dataclass(frozen=True)
class Chunk:
    start_byte: int
    end_byte: int
    start_line: int
    end_line: int
    heading: int | None
    sha256: str
    text: str


@dataclass(frozen=True)
class Document:
    path: str
    blob_oid: str
    raw: bytes
    sha256: str
    headings: tuple[Heading, ...]
    chunks: tuple[Chunk, ...]


def line_offsets(raw: bytes) -> list[int]:
    offsets = [0]
    offsets.extend(match.end() for match in _LINE_ENDING.finditer(raw))
    if offsets[-1] != len(raw):
        offsets.append(len(raw))
    return offsets


def retrieval_text(raw: bytes) -> str:
    return _LINE_ENDING.sub(b"\n", raw).decode("utf-8").strip()


def _visible_text(inline: Token, code: Callable[[str], str] | None = None) -> str | None:
    """Read link labels and inline code without rendering HTML or following links."""
    parts = []
    for child in inline.children or ():
        if child.type == "text":
            parts.append(child.content)
        elif child.type == "code_inline":
            parts.append(code(child.content) if code else f"`{child.content}`")
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
        elif child.tag not in {"em", "strong", "a"}:
            return None
    return " ".join("".join(parts).split())


def inline_text(title: str, *, code: Callable[[str], str] | None = None) -> str | None:
    return _visible_text(MarkdownIt("commonmark").parseInline(title)[0], code)


def notice_blocks(source: str) -> list[str] | None:
    """Keep a notice's paragraphs together. A sibling list item starts a new notice.

    This is a decision view only. The original Markdown and its maps remain
    authoritative for the quote, digest and citation span.
    """
    blocks: list[str] = []
    start = True
    for token in MarkdownIt("commonmark").parse(source):
        if token.type == "list_item_open" and token.level == 1:
            # Nested items qualify their parent even without a repeated label.
            start = True
        elif token.type == "inline":
            text = _visible_text(token)
            if text is None:
                return None
            if start:
                blocks.append(text)
                start = False
            else:
                blocks[-1] += " " + text
        elif token.tag not in {"p", "ul", "ol", "li"}:
            # A fence, quote, heading or HTML block can change the scope.
            return None
    return blocks


def _markdown_blocks(source: str) -> Iterator[tuple[int, int, str, int, str]]:
    tokens = MarkdownIt("commonmark").enable("table").disable("inline").parse(source)
    for index, token in enumerate(tokens):
        # A list, table, or quote owns its nested maps.
        if token.level == 0 and token.map is not None:
            start, end = token.map
            if token.type == "heading_open":
                yield start, end, token.type, int(token.tag[1:]), tokens[index + 1].content.strip()
            else:
                yield start, end, token.type, 0, ""


def _rst_blocks(raw: bytes, offsets: list[int]) -> Iterator[tuple[int, int, str, int, str]]:
    """Collect outer source spans without interpreting directives, roles or substitutions."""
    lines = [
        raw[start:end].decode("utf-8").rstrip("\r\n")
        for start, end in zip(offsets, offsets[1:], strict=False)
    ]
    levels: dict[tuple[str, bool], int] = {}

    def adornment(line: str) -> str:
        return line[0] if line and line[0] in _RST_ADORNMENT and not line.strip(line[0]) else ""

    def heading(index: int) -> tuple[int, str, int]:
        top = adornment(lines[index])
        title_index = index + bool(top)
        if title_index + 1 >= len(lines):
            return 0, "", 0
        title = lines[title_index].rstrip()
        bottom = adornment(lines[title_index + 1].rstrip())
        if (
            not title
            or title[0].isspace()
            or title.startswith("..")
            or not bottom
            or len(lines[title_index + 1].rstrip()) < len(title)
            or (top and (top != bottom or lines[index] != lines[title_index + 1].rstrip()))
        ):
            return 0, "", 0
        key = (bottom, bool(top))
        if key not in levels and len(levels) == 6:
            return 0, "", 0
        return title_index + 2, title, levels.setdefault(key, len(levels) + 1)

    start = 0
    while start < len(lines):
        if not lines[start].strip():
            start += 1
            continue
        end, title, level = heading(start)
        if level:
            yield start, end, "heading", level, title
        else:
            end = start + 1
            while end < len(lines) and lines[end].strip():
                end += 1
            # Keep an explicitly indented body with its directive/literal introduction.
            while end + 1 < len(lines) and (
                not lines[end + 1].strip() or lines[end + 1][0].isspace()
            ):
                end += 1
            if end < len(lines) and lines[end].strip() and lines[end][0].isspace():
                while end < len(lines) and (not lines[end].strip() or lines[end][0].isspace()):
                    end += 1
            yield start, end, "reStructuredText block", 0, ""
        start = end


def parse_document(
    path: str,
    blob_oid: str,
    raw: bytes,
    limits: Limits,
    chunk_budget: int,
) -> Document:
    if len(raw) > limits.file_bytes:
        raise RefboundError(f"{path!r} exceeds the {limits.file_bytes}-byte file limit")
    try:
        source = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RefboundError(f"{path!r} is not valid UTF-8 at byte {error.start}") from error
    if "\x00" in source:
        raise RefboundError(f"{path!r} contains a NUL byte")
    offsets = line_offsets(raw)
    blocks = (
        _rst_blocks(raw, offsets)
        if path.lower().endswith((".rst", ".txt"))
        else _markdown_blocks(source)
    )
    headings: list[Heading] = []
    chunks: list[Chunk] = []
    stack: list[int] = []
    pending: tuple[int, int] | None = None

    def emit(start: int, end: int) -> None:
        if len(chunks) >= chunk_budget:
            raise RefboundError(f"snapshot exceeds the {limits.chunks}-chunk limit")
        chunk_raw = raw[offsets[start] : offsets[end]]
        chunks.append(
            Chunk(
                offsets[start],
                offsets[end],
                start + 1,
                end,
                stack[-1] if stack else None,
                sha256(chunk_raw).hexdigest(),
                retrieval_text(chunk_raw),
            )
        )

    for start, end, kind, level, title in blocks:
        if not 0 <= start < end < len(offsets):
            raise RefboundError(f"{path!r} has an unsupported source map")
        if offsets[end] - offsets[start] > limits.chunk_bytes:
            raise RefboundError(
                f"{path!r}, line {start + 1}: {kind} exceeds the "
                f"{limits.chunk_bytes}-byte indivisible block limit"
            )
        if level:
            if pending is not None:
                emit(*pending)
                pending = None
            while stack and headings[stack[-1]].level >= level:
                stack.pop()
            headings.append(
                Heading(
                    level,
                    title,
                    start + 1,
                    stack[-1] if stack else None,
                )
            )
            stack.append(len(headings) - 1)
            emit(start, end)
            continue
        if pending is not None:
            if start < pending[1]:
                raise RefboundError(f"{path!r} has overlapping source maps")
            if offsets[end] - offsets[pending[0]] <= limits.target_chunk_bytes:
                pending = (pending[0], end)
                continue
            emit(*pending)
        pending = (start, end)

    if pending is not None:
        emit(*pending)
    return Document(path, blob_oid, raw, sha256(raw).hexdigest(), tuple(headings), tuple(chunks))
