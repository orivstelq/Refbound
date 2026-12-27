"""Turn accepted hybrid evidence into cited claims for one exact version."""

import sqlite3
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import monotonic

from refbound.application import decode_json, query_index
from refbound.embeddings import ModelSettings, embedding_runtime
from refbound.generator import (
    MAX_OUTPUT_BYTES,
    GenerationInput,
    GeneratorSettings,
    examples,
    generate,
    parse_selections,
)
from refbound.grounding import Claim as Claim
from refbound.grounding import (
    direct_rationale,
    excerpt_choices,
    grounded_claim,
    lifecycle_answers,
    missing_rationale,
)
from refbound.inputs import InputError, RefboundError
from refbound.propositions import Stance, explicit_proposition
from refbound.ranking import RetrievalSettings
from refbound.reranker import RerankSettings, reranking_runtime
from refbound.resolution import Diagnostic, resolve_version
from refbound.retrieval import QueryResult, Trace, TrustRun
from refbound.signals import facets, warnings
from refbound.store import Binding, Citation, verify_citation
from refbound.support import exclusive, facet_context, responsive
from refbound.windows import callable_name, windows


@dataclass(frozen=True)
class Answer:
    requested_package: str
    requested_version: str
    verdict: str
    diagnostics: tuple[Diagnostic, ...]
    scope: Binding | None = None
    claims: tuple[Claim, ...] = ()
    citations: dict[str, Citation] = field(default_factory=dict)
    unsupported: tuple[str, ...] = ()
    representation_fingerprint: str | None = None
    reranker_fingerprint: str | None = None
    policy_fingerprint: str | None = None
    generator: str | None = None
    response_schema_version: int = 1
    facet_outcomes: dict[str, Stance] = field(default_factory=dict)

    def failure(self, verdict: str, code: str, message: str) -> "Answer":
        return replace(self, verdict=verdict, diagnostics=(Diagnostic(code, message[:500]),))


def parse_claims(raw: str, data: GenerationInput) -> tuple[Claim, ...]:
    """Reject the whole response on any invalid claim or out-of-band answer text."""
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_OUTPUT_BYTES:
        raise ValueError("invalid response size")
    value = decode_json(raw)
    if (
        isinstance(value, dict)
        and value.keys() == {"claims", "abstain"}
        and value["claims"] == []
        and value["abstain"] is True
    ):
        return ()
    if not isinstance(value, dict) or value.keys() != {"claims"}:
        raise ValueError("expected claims object")
    rows = value["claims"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
        raise ValueError("expected one to eight claims")
    snippets = examples(data)
    if snippets:
        row = rows[0]
        if (
            len(rows) != 1
            or not isinstance(row, dict)
            or row.keys() != {"citation_id", "example"}
            or row["citation_id"] != "S1"
            or type(row["example"]) is not int
            or not 1 <= row["example"] <= len(snippets)
        ):
            raise ValueError("invalid example or citation ID")
        snippet = snippets[row["example"] - 1].code
        if warnings(snippet):
            raise ValueError("unsafe example")
        return (Claim(snippet, "S1"),)
    raise ValueError("expected a cited example")


def _verified_sources(database: Path, result: QueryResult) -> dict[str, Citation]:
    target = resolve_version(result.requested_package, result.requested_version, None).target
    if (
        target is None
        or result.scope is None
        or result.sufficiency != "calibrated"
        or result.mode != "hybrid"
        or not result.policy_fingerprint
        or not 1 <= len(result.evidence) <= 8
    ):
        raise RefboundError("expected accepted evidence for one resolved scope")
    sources = {}
    for i, item in enumerate(result.evidence, 1):
        # Only the exact occurrence selected by the reranker can enter the prompt.
        if len(item.occurrences) != 1 or item.scope != result.scope or item.warnings:
            raise RefboundError("unexpected accepted occurrence or scope")
        citation = item.occurrences[0]
        ref = citation.reference
        if (
            ref is None
            or item.reranker is None
            or ref.reference_id != item.reranker.citation_reference_id
            or ref.chunk_sha256 != item.candidate_id
            or ref.commit != result.scope.commit
            or ref.repository != result.scope.repository
        ):
            raise RefboundError("accepted citation disagrees with reranking or snapshot")
        sources[f"S{i}"] = verify_citation(
            database, target.package, target.version, ref, citation.quote
        )
    return sources


def ask_index(
    database: Path,
    package: str,
    question: str,
    version: str,
    model: ModelSettings,
    retrieval: RetrievalSettings,
    reranker: RerankSettings,
    policy: Path,
    generator: GeneratorSettings | None,
) -> Answer:
    answer = Answer(package[:200], version[:128], "RETRIEVAL_UNAVAILABLE", ())
    try:
        with (
            embedding_runtime(model) as embedder,
            reranking_runtime(model.root, reranker) as ranker,
        ):
            result = query_index(
                database,
                package,
                question,
                lambda raw: embedder.embed([raw], query=True)[0],
                retrieval,
                TrustRun(ranker.score, reranker, policy),
                version=version,
            )
    except InputError:
        raise
    except (RefboundError, OSError, sqlite3.Error, ImportError) as error:
        return answer.failure("RETRIEVAL_UNAVAILABLE", "RETRIEVAL_FAILED", str(error))

    return answer_from_query(database, question, result, model.root, generator)


def answer_from_query(
    database: Path,
    question: str,
    result: QueryResult,
    model_root: Path,
    generator: GeneratorSettings | None,
    *,
    trace: Trace | None = None,
) -> Answer:
    """Replay the policy-selected sources before constructing any claim."""
    assert result.requested_version is not None
    answer = Answer(
        result.requested_package,
        result.requested_version,
        result.verdict,
        result.diagnostics,
        scope=result.scope,
        representation_fingerprint=result.representation_fingerprint,
        reranker_fingerprint=result.reranker_fingerprint,
        policy_fingerprint=result.policy_fingerprint,
    )
    signals = result.decision_signals
    if result.verdict in {"VERSION_UNAVAILABLE", "VERSION_AMBIGUOUS", "RETRIEVAL_UNAVAILABLE"}:
        return answer
    if result.verdict == "INSUFFICIENT_EVIDENCE":
        return replace(answer, unsupported=signals.missing_requirements if signals else ())
    if (
        result.verdict not in {"SUFFICIENT_EVIDENCE", "PARTIAL_EVIDENCE"}
        or signals is None
        or not signals.supported_facets
        or bool(signals.missing_requirements) != (result.verdict == "PARTIAL_EVIDENCE")
    ):
        return answer.failure("RETRIEVAL_UNAVAILABLE", "POLICY_REQUIRED", "invalid policy decision")
    try:
        verify_start = monotonic()
        sources = _verified_sources(database, result)
    except (RefboundError, OSError, sqlite3.Error, UnicodeError) as error:
        return answer.failure("RETRIEVAL_UNAVAILABLE", "PROVENANCE_INVALID", str(error))
    if trace is not None:
        trace("citation_replay", {"seconds": monotonic() - verify_start, "sources": sources})
    answers = lifecycle_answers(signals.supported_facets, sources)
    outcomes: dict[str, Stance] = {}
    for facet in signals.supported_facets:
        proposition, conflict = explicit_proposition(facet, sources)
        if proposition:
            answers[facet] = Claim(proposition.text, proposition.source_id)
            outcomes[facet] = proposition.stance
        elif conflict:
            answers[facet] = None
    for facet, window in signals.windows.items():
        for key, source in sources.items():
            if source.reference and source.reference.chunk_sha256 == window.parent:
                try:
                    if facet not in signals.supported_facets or not responsive(
                        facet_context(facet, facets(question)), source, window
                    ):
                        raise ValueError("invalid responsive window")
                    if window.kind == "call":
                        method = callable_name(facet, source)
                        if not method or (window.start, window.end) != (
                            source.start_byte,
                            source.end_byte,
                        ):
                            raise ValueError("invalid source method")
                        text = method
                    else:
                        if window not in windows(window.parent, source):
                            raise ValueError("incomplete source unit")
                        raw_window = window.read(source)
                        text = " ".join(raw_window.split())
                        if window.kind == "example" or "```" in raw_window:
                            # Do not flatten indentation or turn a sample
                            # into a statement of fact.
                            text = raw_window.strip()
                        if window.subject:
                            # Reconstruct only the relationship encoded by
                            # the replayed directive and its indented field.
                            if text.startswith(":raises ") and ": " in text:
                                name, _, condition = text.removeprefix(":raises ").partition(": ")
                                if condition.startswith("If "):
                                    text = f"{window.subject} raises {name} if {condition[3:]}"
                                else:
                                    text = f"{window.subject} raises {name}. {condition}"
                            else:
                                text = f"{window.subject} | {text}"
                        # A trailing introduction or rhetorical question is not a claim.
                        if text.endswith(("?", ":")) and ". " in text:
                            body, _, last = text.rpartition(". ")
                            if last.endswith("?") or last.lower().startswith(
                                ("you can ", "the following ", "the logic ")
                            ):
                                text = body + "."
                        if exclusive(facet, text):
                            outcomes[facet] = "negative"
                            text = "No. " + text
                except ValueError as error:
                    return answer.failure("RETRIEVAL_UNAVAILABLE", "PROVENANCE_INVALID", str(error))
                answers[facet] = Claim(text, key)
                break
        else:
            return answer.failure("RETRIEVAL_UNAVAILABLE", "PROVENANCE_INVALID", "missing parent")
    remaining = tuple(
        f
        for f in signals.supported_facets
        if f not in answers and not missing_rationale(f, sources)
    )
    if explanation := direct_rationale(remaining, sources):
        answers.update(dict.fromkeys(remaining, explanation))
        remaining = ()
    data = GenerationInput(remaining, {k: s.quote for k, s in sources.items()})
    snippets = examples(data)
    if remaining and not snippets:
        data = replace(data, choices=excerpt_choices(remaining, sources))
    should_generate = bool(remaining and (snippets or any(data.choices)))
    if trace is not None:
        trace(
            "responsive",
            {
                "direct": answers.copy(),
                "missing_rationales": tuple(
                    f for f in signals.supported_facets if f not in answers and f not in remaining
                ),
                "choices": dict(zip(remaining, data.choices, strict=True)) if data.choices else {},
                "examples": snippets,
                "generation_required": should_generate,
            },
        )
    if should_generate and generator is None:
        return answer.failure(
            "GENERATION_UNAVAILABLE",
            "GENERATOR_NOT_CONFIGURED",
            "configure [generator] in the local TOML file",
        )
    try:
        if should_generate and generator is not None:
            answer = replace(answer, generator=generator.model)
            started = monotonic()
            raw = generate(model_root, generator, data)
            generated: dict[str, Claim | None] = {}
            if snippets:
                (facet,) = remaining
                generated[facet] = grounded_claim(facet, parse_claims(raw, data), sources)
            else:
                selections = parse_selections(raw, data)
                for facet, options, index in zip(remaining, data.choices, selections, strict=True):
                    # Options are already responsive excerpts of replayed sources.
                    # In particular, a zero remains an abstention for this facet.
                    if index:
                        key, excerpt = options[index - 1]
                        generated[facet] = Claim(excerpt, key)
            if trace is not None:
                trace("generation", {"seconds": monotonic() - started, "claims": generated})
            answers.update(generated)
    except TimeoutError:
        return answer.failure("GENERATION_UNAVAILABLE", "GENERATOR_TIMEOUT", "generation timed out")
    except (RefboundError, OSError) as error:
        return answer.failure("GENERATION_UNAVAILABLE", "GENERATOR_FAILED", str(error))
    except (ValueError, RecursionError):
        return answer.failure(
            "GENERATION_UNAVAILABLE", "INVALID_GENERATION", "invalid or uncited model output"
        )
    # Deduplicate the actual output, retaining the facets each surviving
    # excerpt independently answered. Retrieval coverage is only an upper bound.
    coverage: dict[Claim, set[str]] = {}
    for facet in signals.supported_facets:
        if claim := answers.get(facet):
            coverage.setdefault(claim, set()).add(facet)
    claims = tuple(coverage)
    covered = {part for parts in coverage.values() for part in parts}
    unsupported = tuple(f for f in facets(question) if f not in covered)
    verdict = "SUFFICIENT_EVIDENCE"
    if unsupported:
        verdict = "PARTIAL_EVIDENCE" if claims else "INSUFFICIENT_EVIDENCE"
    if covered != set(signals.supported_facets):
        answer = answer.failure(
            verdict,
            "UNSUPPORTED_ANSWER",
            "no directly responsive excerpt for one or more question facets",
        )
    return replace(
        answer,
        verdict=verdict,
        claims=claims,
        citations={claim.citation_id: sources[claim.citation_id] for claim in claims},
        unsupported=unsupported,
        facet_outcomes=outcomes,
    )


def _display(text: str) -> str:
    return "".join(char if char.isprintable() else " " for char in text)


def render(answer: Answer) -> str:
    lines = []
    for claim in answer.claims:
        if "```" in claim.text or any(
            marker in claim.text for marker in (".. code-block::", ".. code::", ".. sourcecode::")
        ):
            lines.append(f"[{claim.citation_id}]")
            lines.extend("    " + _display(line) for line in claim.text.splitlines())
        elif "\n" in claim.text:
            lines.append(f"Python example [{claim.citation_id}]")
            lines.extend("    " + line for line in claim.text.splitlines())
        else:
            lines.append(f"{claim.text} [{claim.citation_id}]")
    if lines:
        lines.extend(("", "Sources"))
        for key, citation in answer.citations.items():
            ref = citation.reference
            assert ref is not None
            lines.append(
                f"[{key}] {ref.package} {ref.version}  {ref.repository}@{ref.commit}  "
                f"{_display(ref.source_path)}:{ref.start_line}-{ref.end_line}"
            )
            excerpt = _display(citation.quote).strip()
            if len(excerpt) > 280:
                # A release notice can be far below the start of its chunk.
                claim = next(c for c in answer.claims if c.citation_id == key)
                start = excerpt.find(_display(claim.text))
                if start > 0 and start + len(claim.text) > 277:
                    excerpt = "..." + excerpt[start:]
            lines.append("    " + (excerpt[:277] + "..." if len(excerpt) > 280 else excerpt))
    else:
        lines.append(answer.verdict.replace("_", " ").capitalize())
        lines.extend(f"{d.code}  {_display(d.message)}" for d in answer.diagnostics)
    if answer.unsupported:
        lines.extend(("", "Unsupported by the indexed sources"))
        lines.extend(f"- {_display(part)}" for part in answer.unsupported)
    return "\n".join(lines)
