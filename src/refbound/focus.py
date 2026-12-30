"""Local evidence views for a second pass inside an exact-snapshot ranking."""

import math
from dataclasses import dataclass

from refbound.inputs import RefboundError
from refbound.signals import _terms, heading_context
from refbound.store import Citation

FOCUS_POOL = 10
NEIGHBOR_BYTES = 1100


@dataclass(frozen=True)
class Block:
    citation: str
    start: int
    end: int
    text: str


def blocks(source: Citation) -> tuple[Block, ...]:
    """Partition an already verified parent, retaining byte ranges and entire fences."""
    ref = source.reference
    if ref is None or source.citation_status != "verified":
        raise RefboundError("missing verified occurrence")
    raw = source.quote.encode()
    if not raw or source.end_byte - source.start_byte != len(raw):
        raise RefboundError("invalid parent range")
    result = []
    start = end = 0
    fence = b""
    for line in raw.splitlines(keepends=True):
        end += len(line)
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[:1]):
                fence = b""
        elif stripped.startswith((b"```", b"~~~")):
            fence = stripped[: len(stripped) - len(stripped.lstrip(stripped[:1]))]
        if end == len(raw) or (not fence and not stripped and raw[start:end].strip()):
            result.append(
                Block(
                    ref.reference_id,
                    source.start_byte + start,
                    source.start_byte + end,
                    raw[start:end].decode(),
                )
            )
            start = end
    return tuple(result)


def focused_inputs(question: str, parents: tuple[Citation, ...]) -> list[str]:
    """Choose a compact view for scoring only. Citations always retain their full parent."""
    if not 1 <= len(parents) <= FOCUS_POOL:
        raise RefboundError("invalid focus pool size")
    # Only the already verified members of this request contribute to term weights.
    scope = None
    for parent in parents:
        ref = parent.reference
        if ref is None:
            raise RefboundError("missing focus reference")
        current = ref.package, ref.version, ref.repository, ref.commit
        if scope is not None and current != scope:
            raise RefboundError("focus pool crosses snapshot boundaries")
        scope = current
    words = _terms(question)
    terms = [_terms(p.quote) for p in parents]
    weight = {t: math.log(1 + len(parents) / (0.5 + sum(t in doc for doc in terms))) for t in words}

    def importance(block: Block) -> float:
        hits = words & _terms(block.text)
        return math.fsum(weight[t] for t in hits) / math.sqrt(1 + (block.end - block.start) / 700)

    inputs = []
    for p in parents:
        units = blocks(p)
        best = max(range(len(units)), key=lambda j: importance(units[j]))
        left = right = best
        # Include preceding context first. A long central block stays intact.
        for j in (best - 1, best + 1):
            if (
                0 <= j < len(units)
                and units[max(j, right)].end - units[min(j, left)].start <= NEIGHBOR_BYTES
            ):
                left, right = min(j, left), max(j, right)
        inputs.append(
            heading_context(p) + "\n\n" + "".join(b.text for b in units[left : right + 1])
        )
    return inputs
