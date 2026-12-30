"""Classify failed requests in an exposed retrieval_diagnosis trace."""

import json
import sys
from pathlib import Path
from typing import Any


def attribution(row: dict[str, Any], review: str | None = None) -> dict[str, Any]:
    result, answer, stages = row["result"], row["answer"], row["stages"]
    ranks = row["first_ranks"]
    diagnostics = {d["code"] for d in answer["diagnostics"]}
    if review:
        reason = review
    elif not row["scope_ok"]:
        reason = "version_resolution"
    elif answer["verdict"] in ("RETRIEVAL_UNAVAILABLE", "GENERATION_UNAVAILABLE"):
        reason = (
            "invalid_generation" if "INVALID_GENERATION" in diagnostics else "operational_failure"
        )
    elif not row["indexed"].get("anchor_bytes_match"):
        reason = "missing_source_evidence"
    elif not row["gold"]:
        reason = "lost_qualifier_or_split_anchor"
    elif ranks.get("reranked") is None:
        reason = (
            "wrong_occurrence"
            if ranks.get("fused") and ranks["fused"] <= 20
            else "incorrect_retrieval"
        )
    elif answer["claims"]:
        reason = "semantic_review_required"
    elif result["evidence"]:
        reason = "unresponsive_excerpts"
    elif stages.get("evidence_policy", {}).get("conflicting_facets"):
        reason = "polarity_veto"
    elif not stages.get("windows", {}).get("rankings"):
        reason = "lexical_or_context_veto"
    else:
        reason = "insufficient_score_or_agreement"
    return {
        "case": row["case"],
        "reason": reason,
        "scope": row["scope_ok"],
        "ranks": ranks,
        "indexed": row["indexed"].get("anchor_bytes_match"),
        "facets": stages.get("evidence_policy", {}).get("facets"),
        "selected": stages.get("windows", {}).get("selected"),
        "accepted": result["verdict"],
        "claim_selection": stages.get("responsive"),
        "generation": stages.get("generation"),
        "replay": row["replay"],
        "answer": answer["verdict"],
        "diagnostics": sorted(diagnostics),
    }


if __name__ == "__main__":
    reviews = json.loads(Path(sys.argv[2]).read_text()) if len(sys.argv) > 2 else {}
    for line in Path(sys.argv[1]).read_text().splitlines():
        row = json.loads(line)
        if "case" not in row:
            continue
        if row["case"] in reviews or (
            row["kind"] in ("full", "negative", "partial") and not row["answer"]["claims"]
        ):
            print(json.dumps(attribution(row, reviews.get(row["case"]))))
