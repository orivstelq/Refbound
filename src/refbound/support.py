"""Facet-local extraction and verification over the bounded reranker pool."""

import math
import re
from collections.abc import Callable
from dataclasses import replace
from time import monotonic

from refbound.grounding import excerpt_choices
from refbound.inputs import RefboundError
from refbound.lifecycle import in_scope
from refbound.policy import Decision
from refbound.propositions import explicit_proposition, lifecycle_intent
from refbound.reranker import Score
from refbound.resolution import Diagnostic
from refbound.signals import CandidateSignals, heading_context, warnings
from refbound.store import Citation
from refbound.windows import Window, callable_name, shortlist, terms

_PRIVATE = re.compile(r"\b(?:my|our|deployed|deployment|staging|production)\b", re.I)
_POLAR = re.compile(r"^(?:does|do|can|will|would|is|are|may|should|could)\b", re.I)
_DENIAL = re.compile(
    r"\b(?:never|not|cannot|forbidden|prohibited|unsupported|mutually exclusive|"
    r"disallowed|incompatible|no longer|instead of|\w+n['’]t)\b",
    re.I,
)
_RULE = re.compile(
    r"\b(?:default|always|must|only|if|when|required|will|can|allows?|includes?|included|excludes?|excluded)\b",
    re.I,
)
_HINT = re.compile(r"`([\w.]+)`|\b(__\w+__|[a-z]+_\w+|[A-Za-z]+[a-z][A-Z]\w*|[A-Z]{4,})\b")
_PAIR = re.compile(r"(?i)\bboth\s+`?(\w+)`?\s+and\s+`?(\w+)`?\b")
_EXCLUSIVE = re.compile(r"(?i)\b(?:mutually exclusive|forbidden to (?:set|specify|use) both)\b")


def exclusive(facet: str, text: str) -> bool:
    pair = _PAIR.search(facet)
    if (
        not pair
        or pair[1] == pair[2]
        or re.search(r"(?i)\b(?:except|unless|if|when|without|instead|not|during)\b", facet)
        or re.search(r"(?i)\b(?:except|unless|however|but|only if)\b", text)
        or not re.match(r"(?i)^can (?:i|we|you) (?:set|use|supply|pass|specify) ", facet)
    ):
        return False
    for statement in re.split(r"(?<=[.!?])\s+", text):
        if _EXCLUSIVE.search(statement) and not re.search(
            r"(?i)\b(?:not|unless|except|if|when|only|sometimes)\b", statement
        ):
            ordered = rf"(?<!\w)`?{re.escape(pair[1])}`? and `?{re.escape(pair[2])}`?(?!\w)"
            if re.search(ordered, statement):
                return True
    return False


def _negative(part: str, text: str) -> bool:
    # Compare the sentence about the requested predicate. Negation of a
    # neighboring fact does not contradict a matching positive statement.
    pieces = re.split(r"(?<=[.!?])\s+", text)
    relevant = max(pieces, key=lambda sentence: len(terms(sentence) & terms(part)))
    return bool(
        _DENIAL.search(relevant) or re.search(r"(?i)\bno (?:way|support|longer)\b", relevant)
    )


def responsive(facet: str, source: Citation, window: Window) -> bool:
    """A high similarity score alone cannot establish the requested relationship."""
    raw = window.read(source)
    text = " ".join(raw.split())
    if re.search(r"(?i)\b(?:while|whereas|unlike|compared (?:to|with))\b", text):
        return False
    if not text or not text.isprintable() or warnings(text) or not in_scope(source):
        return False
    q = facet.casefold()
    if _PRIVATE.search(q) or lifecycle_intent(facet):
        return False
    if "rather than" in q:
        return window.kind == "call" and bool(callable_name(facet, source))
    # Ignore sample literals when checking whether the introduction
    # establishes the predicate. Preserve the example for display.
    if "```" in raw:
        intro, _, rest = raw.partition("```")
        if (
            window.kind != "paragraph"
            or not intro.rstrip().endswith(":")
            or rest.count("```") != 1
            or rest.partition("```")[2].strip()
        ):
            return False
        text = " ".join(intro.split())
    if re.search(r"\?\s+(?:while|when|what|how|is|are|why|can)\b", raw, re.I):
        return False
    if window.kind == "code" or text.startswith((".. ", "#", "@", "<", "[", ">>>")):
        return False
    words = terms(facet)
    if window.kind == "directive":
        if re.match(r":(?:raises?|except)\b", text) and "exception" not in words:
            return False
        if text.startswith(":param") and not re.search(r"\b(?:param(?:eter)?|argument)\b", q):
            return False
    subject = window.subject
    if subject and not re.search(r"(?<!\w)" + re.escape(subject.split(".")[-1]) + r"(?!\w)", facet):
        subject = ""
    hits = terms(text + " " + subject) & words
    if window.subject and not terms(text) & (words - terms(subject)):
        return False
    if len(hits) < 2 or len(hits) / max(1, len(words)) < 0.35:
        return False
    for quoted, identifier in _HINT.findall(facet):
        name = quoted or identifier
        if not re.search(
            r"(?<!\w)" + re.escape(name) + r"(?!\w)",
            text + " " + subject + " " + heading_context(source),
        ):
            return False
    if re.search(r"\b(?:why|reason|cause)\b", q):
        return False  # Use the existing ordered rationale verifier.
    if re.search(r"\b(?:exception|error|raise[ds]?)\b", q) and not re.search(
        r"\b(?:exceptions?|errors?|raise[ds]?|raising|fails?)\b|\w+(?:Error|Exception)\b",
        text,
        re.I,
    ):
        return False
    if "return type" in q and not re.search(r"(?i)\b(?:rtype|typed?|returns?)\b", text):
        return False
    if q.startswith("where ") and not re.search(
        r"\b(?:set on|defined in|stored in|located|under|inside|directory|file|appear(?:s)? in)\b",
        text,
        re.I,
    ):
        return False
    # A temporal qualifier belongs to the event before it. Require that
    # event in the window to avoid matching a different operation.
    if _POLAR.match(facet):
        event, separator, _ = q.partition(" after ")
        if separator and (
            not (terms(event) & hits)
            or not re.search(
                r"\b(?:before|after|until|once|first|then|when|prior|following)\b", text, re.I
            )
        ):
            return False
    if "?" in text and not text.endswith("?"):
        return False
    if q.startswith("when ") and not re.search(
        r"\b(?:before|after|first|once|until|when|during|on|if)\b", text, re.I
    ):
        return False
    if (
        q.startswith("how ")
        and not re.match(r"how (?:long|many|much)\b", q)
        and not re.search(
            r"\b(?:use|using|set|setting|pass|call|add|run|enable|disable|specify|via|with|by)\b",
            text,
            re.I,
        )
    ):
        return False
    if re.search(r"\b(?:how many|how long|how much)\b", q) and not re.search(
        r"\d|\b(?:once|twice|unlimited|never)\b", text
    ):
        return False
    if "default" in words and not re.search(r"(?i)(?<!non-)\bdefaults?\b", text):
        return False
    if "both" in q.split() and not re.search(
        r"\b(?:both|together|mutually exclusive|same time)\b", text, re.I
    ):
        return False
    if "without" in q.split() and not re.search(r"\b(?:without|by default|unless)\b", text, re.I):
        return False
    numbers = set(re.findall(r"(?<!\w)\d+(?:\.\d+)?\b", q))
    if not numbers.issubset(set(re.findall(r"(?<!\w)\d+(?:\.\d+)?\b", text))):
        return False
    if _POLAR.match(facet) and not (_DENIAL.search(text) or _RULE.search(text)):
        return False
    return bool(
        re.search(
            r"\b(?:is|are|be|has|have|use|returns?|sets?|first|accepts?|takes?|does|do)\b",
            text,
            re.I,
        )
        or _RULE.search(text)
        or _DENIAL.search(text)
        or re.match(r":(?:raises?|returns?|rtype|except)\b", text)
    )


def _bound_field(part: str, window: Window, source: Citation) -> bool:
    """An explicit field is a typed relation, even if the parent was truncated."""
    if window.kind != "directive" or not window.subject:
        return False
    text = " ".join(window.read(source).split())
    if match := re.match(r":(?:raises?|except) (\w+(?:\.\w+)*): (.+)", text):
        if match[1] in part.split() and part.casefold().startswith("when "):
            return True
        return bool(
            "exception" in terms(part)
            and len(terms(part) & terms(match[2])) >= 2
            and (window.subject in part or not _HINT.search(part))
        )
    return False


def contextual_decision(
    base: Decision,
    rows: list[CandidateSignals],
    sources: dict[str, Citation],
    parts: tuple[str, ...],
    score: Score,
    limit: int,
    deadline: float,
    trace: Callable[[str, object], None] | None,
) -> Decision:
    if base.signals.query_truncated or not sources:
        return base
    eligible = {
        r.candidate_id: sources[r.candidate_id]
        for r in rows
        if r.explicit_symbol_present and not r.warnings
    }
    pool = dict(list(eligible.items())[:8])
    chosen: dict[str, Window] = {}
    supported = set(base.signals.supported_facets)
    accepted = list(base.accepted)
    records = {}
    for part in parts:
        if (
            _PRIVATE.search(part)
            or lifecycle_intent(part)
            or re.search(r"\b(?:why|reason|cause)\b", part, re.I)
        ):
            continue
        prop, conflict = explicit_proposition(part, eligible)
        if prop or conflict:
            continue
        if "rather than" in part.casefold():
            candidates = [
                Window(k, c.start_byte, c.end_byte, "call")
                for k, c in pool.items()
                if len(c.quote.encode()) <= 1800 and callable_name(part, c) and in_scope(c)
            ]
            if len(candidates) != 1:
                continue
        else:
            candidates = [w for w in shortlist(part, pool) if responsive(part, pool[w.parent], w)]
        # Simple statements already covered by the exact selector retain its
        # bounded decoder, abstention and error contract.
        if (
            part in supported
            and excerpt_choices((part,), {k: eligible[k] for k in accepted if k in eligible})[0]
        ):
            continue
        if not candidates:
            continue
        texts = [
            heading_context(pool[w.parent]) + "\n" + w.subject + "\n" + w.read(pool[w.parent])
            for w in candidates
        ]
        scores = score(part, texts)
        if len(scores) != len(candidates) or any(not math.isfinite(r.score) for r in scores):
            raise RefboundError("invalid window score")
        if monotonic() >= deadline:
            raise RefboundError("window verification exceeded its time budget")
        ranked = sorted(zip(candidates, scores, strict=True), key=lambda pair: -pair[1].score)
        records[part] = ranked
        passing = [
            (w, r.score)
            for w, r in ranked
            if not r.query_truncated
            and not r.passage_truncated
            and (
                r.score >= 2
                or exclusive(part, " ".join(w.read(pool[w.parent]).split()))
                or w.kind == "call"
                or _bound_field(part, w, pool[w.parent])
            )
        ]
        if not passing:
            continue
        # Prefer a declaration's explicit exception conditions over a
        # generic class description. Do not choose between conflicting fields.
        fields = [(w, v) for w, v in passing if _bound_field(part, w, pool[w.parent])]
        if len(fields) == 1:
            passing = fields
        elif len(fields) > 1:
            continue
        best, value = passing[0]
        text = best.read(pool[best.parent])
        if _POLAR.match(part):
            opposite = any(
                _negative(part, w.read(pool[w.parent])) != _negative(part, text)
                for w, _ in passing[1:]
                if len(terms(part) & terms(w.read(pool[w.parent])))
                >= len(terms(part) & terms(text)) - 1
            )
            if opposite:
                continue
        elif (
            len(passing) > 1
            and value - passing[1][1] < 0.75
            and not re.search(r"(?i)\b(?:must|shall|required)\b", text)
            and not any(r.agreement for r in rows if r.candidate_id == best.parent)
        ):
            continue
        if len(parts) == 1:
            accepted = []
        if best.parent not in accepted:
            if len(accepted) >= min(8, limit):
                continue
            accepted.append(best.parent)
        chosen[part] = best
        supported.add(part)
    if trace:
        trace("windows", {"rankings": records, "selected": chosen})
    if not chosen:
        return base
    missing = tuple(f for f in parts if f not in supported)
    return Decision(
        "PARTIAL_EVIDENCE" if missing else "SUFFICIENT_EVIDENCE",
        tuple(accepted),
        (Diagnostic("CONTEXTUAL_SUPPORT", "selected source windows for responsive facets"),),
        replace(
            base.signals,
            supported_facets=tuple(f for f in parts if f in supported),
            missing_requirements=missing,
            windows=chosen,
            relevant_candidates=max(len(accepted), base.signals.relevant_candidates),
        ),
    )
