"""Question boundaries for exploratory retrieval. Never infer answers from the split."""

import re
from dataclasses import dataclass

_CLAUSE = re.compile(
    r"\?\s+(?=\S)|;\s+|,?\s+and\s+(?=(?:how|why|can|will|which|what|does|is|when|"
    r"where|are|do|show|identify|check|find|explain|give|describe|provide)\b)",
    re.I,
)
_CONDITION = re.compile(r"^((?:if|unless|when|given|provided that)\b[^,]+,)", re.I)


@dataclass(frozen=True)
class Requirement:
    key: int
    clause: str
    condition: str
    kind: str
    negated: bool

    @property
    def search(self) -> str:
        return f"{self.condition} {self.clause}".strip()


def requirements(question: str) -> tuple[Requirement, ...]:
    """Keep conditions and coordinated nouns intact. Preserve ambiguous scopes as one."""
    text = question.strip()
    match = _CONDITION.match(text)
    condition = (
        match[1] if match and not re.match(r"when (can|do|does|is|will) ", text, re.I) else ""
    )
    body = text[len(condition) :].strip() or text
    parts = _CLAUSE.split(body)
    if any(not p.strip() or p.count("`") % 2 for p in parts) or len(parts) > 3:
        parts = [body]
    result = []
    for i, p in enumerate(parts, 1):
        kind = next(
            (
                name
                for name, regex in (
                    ("version", r"\b(?:release|version|introduced|patch)\b"),
                    ("migration", r"\b(?:migrate|instead|removed|deprecated)\b"),
                    ("example", r"\b(?:code|example|snippet)\b"),
                    ("exception", r"\b(?:raises?|exception|error)\b"),
                    ("default", r"\bdefault\b"),
                    ("procedure", r"^how\b"),
                    ("symbol", r"\b(?:method|function|class|attribute)\b"),
                )
                if re.search(regex, p.strip(), re.I)
            ),
            "behavior",
        )
        negative = bool(
            re.search(r"\b(?:no|not|cannot|without|never|unsupported)\b|n't\b", p, re.I)
        )
        result.append(Requirement(i, p.strip(), condition, kind, negative))
    return tuple(result)
