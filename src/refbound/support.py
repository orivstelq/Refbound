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


_REASON = re.compile(r"\b(?:why|reason|cause)\b", re.I)
_CONSEQUENCE = re.compile(
    r"\b(?:otherwise|therefore|makes?|causes?|leads? to|results? in|becomes?|can result in)\b", re.I
)
_ORDER = re.compile(
    r"\b(?:before|after|until|once|first|then|when|prior|following|immediately|right away)\b", re.I
)


_CONDITION = re.compile(r"^(?:with|when|if|using)\s+`?([A-Za-z_]\w*)\s*=\s*(\w+)`?\s*,\s*", re.I)


def facet_context(part: str, parts: tuple[str, ...]) -> str:
    """Carry a leading setting only into short dependent follow-up questions."""
    if (
        len(parts) > 1
        and part != parts[0]
        and re.match(r"(?i)^(?:who|when|where|how)\b", part)
        and "=" not in part
        and len(terms(part)) <= 3
    ):
        if condition := _CONDITION.match(parts[0]):
            return condition[0] + part
    return part


def consequence(facet: str, text: str) -> bool:
    """Accept a documented consequence of an action, never an unrelated rationale."""
    if not _REASON.search(facet):
        return False
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
        premise, sep, outcome = sentence.partition(" as ")
        if (
            sep
            and re.search(r"(?i)\b(?:recommend|advise|avoid|only use)\b", premise)
            and re.search(r"(?i)\b(?:will|would|can|could|may)\b", outcome)
            and len(terms(facet) & terms(premise)) >= 2
            and len(terms(facet) & terms(text)) >= 3
        ):
            return True
        marker = _CONSEQUENCE.search(sentence)
        if marker and terms(sentence[marker.end() :]):
            premise = re.split(r";|\bwhereas\b|\bbut\b", sentence[: marker.start()], flags=re.I)[-1]
            shared = terms(facet) & terms(premise)
            if marker.group().casefold().startswith("become") and " if " in sentence:
                shared = terms(facet) & terms(sentence)
            if len(shared) >= 3 and len(shared) * 2 >= len(terms(facet)):
                return True
    return False


def _related_events(facet: str, text: str) -> bool:
    """Bind both events of a temporal question to the same evidence unit."""
    if not _POLAR.match(facet):
        return True
    split = re.split(r"\s+(after|before|while)\s+", facet, maxsplit=1, flags=re.I)
    if len(split) != 3:
        return True
    main, link, condition = split
    words = terms(text)
    event = terms(main)
    if not (words & terms(condition)) or len(words & event) < min(2, len(event)):
        return False
    if link.casefold() == "while":
        return bool(re.search(r"(?i)\b(?:while|when|during)\b", text))
    return bool(_ORDER.search(text))


def _explicit_relation(part: str, text: str, value: float) -> bool:
    """Require a predicate as well as independent topic agreement on near-literal facts."""
    query = terms(part)
    common = query & terms(text)
    if len(common) < 2:
        return False
    clean = " ".join(text.split())
    if consequence(part, clean):
        return True
    if re.search(r"(?i)\b(?:prerequisite|requirement|require[ds]?)\b", part):
        return bool(value >= 0 and re.search(r"(?i)\b(?:must|only|requires?|required)\b", clean))
    if len(common) * 3 < len(query) * 2:
        return False
    return bool(
        value >= 0
        and (
            re.search(
                r"(?i)\b(?:way to|by (?:adding|setting|using)|must|only|"
                r"instead of|cannot|not intended|always set to)\b",
                clean,
            )
            or re.search(r"(?i)^:(?:raises?|except) \w+: if ", clean)
        )
    )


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
    contrast = re.sub(r"(?i)^(?::+\{\w+\}\s+)?while ", "", text)
    if re.search(r"(?i)\b(?:whereas|unlike|compared (?:to|with))\b|\bwhile (?!\w+ing\b)", contrast):
        return False
    if not text or not text.isprintable() or warnings(text) or not in_scope(source):
        return False
    q = facet.casefold()
    if _PRIVATE.search(q) or lifecycle_intent(facet):
        return False
    if window.kind == "example":
        text = " ".join(
            re.split(r"(?m)^\.\. (?:code-block|code|sourcecode)::", raw, maxsplit=1)[0].split()
        )
    text = re.sub(r"^\.\. (?:note|important|tip|warning|caution)::\s*", "", text)
    if condition := _CONDITION.match(facet):
        # The premise has to be in the prose. A different assignment to
        # the same flag often describes the opposite behavior.
        assignment = re.search(r"(?<!\w)" + re.escape(condition[1]) + r"\s*=\s*(\w+)", text)
        if not assignment or assignment[1] != condition[2]:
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
        if (
            re.match(r":(?:raises?|except)\b", text)
            and "exception" not in words
            and not (
                _POLAR.match(facet)
                and re.search(r"(?i)\b(?:require|need|must)\b", facet)
                and re.search(r"(?i)\bif\b.+\b(?:not|without|missing)\b", text)
            )
        ):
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
    for dotted in re.findall(r"(?<![\w.])(?:[A-Za-z_]\w*\.)+[A-Za-z_]\w*\b", facet):
        owner, _, member = dotted.rpartition(".")
        # Method reference pages often bind the class in the heading and
        # write unqualified calls below. A prose mention is insufficient.
        if re.search(
            r"(?<!\w)" + re.escape(owner) + r"(?!\w)", heading_context(source)
        ) and re.search(r"(?<![\w.])" + re.escape(member) + r"\(", text):
            continue
        if not re.search(
            r"(?<!\w)" + re.escape(dotted) + r"(?!\w)",
            text + " " + subject + " " + heading_context(source),
        ):
            return False
    for quoted, identifier in _HINT.findall(facet):
        name = quoted or identifier
        if not re.search(
            r"(?<!\w)" + re.escape(name) + r"(?!\w)",
            text + " " + subject + " " + heading_context(source),
        ):
            return False
    if re.search(r"\b(?:prerequisite|requirement)\b", q) and not re.search(
        r"(?i)\b(?:only|requires?|required|must|need|necessary)\b", text
    ):
        return False
    if _REASON.search(q) and not consequence(facet, text):
        return False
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
    if not _related_events(facet, text):
        return False
    if "?" in text and not text.endswith("?"):
        return False
    if q.startswith("when ") and not re.search(
        r"\b(?:before|after|first|once|until|when|during|on|if|at)\b", text, re.I
    ):
        return False
    if (
        q.startswith("how ")
        and not re.match(r"how (?:long|many|much)\b", q)
        and not re.search(
            r"\b(?:use|using|set|setting|pass|call|add|run|enable|disable|"
            r"specify|via|with|by|adding|way to)\b",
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
            r"\b(?:is|are|be|has|have|use|returns?|sets?|first|accepts?|takes?|does|do|otherwise|makes?|causes?)\b",
            text,
            re.I,
        )
        or _RULE.search(text)
        or _DENIAL.search(text)
        or consequence(facet, text)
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
    # A whole parent may contain opposing values for the same flag.
    # Require a local proof for each affected facet even if the parent passed.
    conditional = {part for part in parts if _CONDITION.match(facet_context(part, parts))}
    supported = set(base.signals.supported_facets) - conditional
    accepted = list(base.accepted) if supported else []
    records = {}
    for part in parts:
        context = facet_context(part, parts)
        if _PRIVATE.search(part) or lifecycle_intent(part):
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
            candidates = [
                w for w in shortlist(context, pool) if responsive(context, pool[w.parent], w)
            ]
        # Simple statements already covered by the exact selector retain its
        # bounded decoder, abstention and error contract.
        if (
            part in supported
            and not _CONDITION.match(context)
            and not _REASON.search(part)
            and excerpt_choices((part,), {k: eligible[k] for k in accepted if k in eligible})[0]
        ):
            continue
        if not candidates:
            continue
        texts = [
            heading_context(pool[w.parent]) + "\n" + w.subject + "\n" + w.read(pool[w.parent])
            for w in candidates
        ]
        scores = score(context, texts)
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
                or _explicit_relation(part, w.read(pool[w.parent]), r.score)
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
                if (terms(part) & terms(text)) <= terms(w.read(pool[w.parent]))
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
    if not chosen and supported == set(base.signals.supported_facets):
        return base
    missing = tuple(f for f in parts if f not in supported)
    if not supported:
        return Decision(
            "INSUFFICIENT_EVIDENCE",
            (),
            (Diagnostic("CONDITION_UNVERIFIED", "no local support for the requested condition"),),
            replace(base.signals, supported_facets=(), missing_requirements=missing, windows={}),
        )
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
