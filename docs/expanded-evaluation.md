# Expanded corpus evaluation protocol

This protocol is separate from original M6. Registry smoke queries, browser examples, and developer-authored regression fixtures are public development material and are ineligible for held-out scoring. There is no expanded held-out dataset or measured retrieval quality claim yet.

## Freeze before prediction

Use the exact release pairs and committed source selections from `refbound libraries`. Include their upstream license notices, commits, Git blobs and source digests in the manifest. Independently author and adjudicate question/evidence rows against those immutable sources, with at least one version contrast per library. Stratify by library, release, answerability (full/partial/none), and intent: basic API facts, explicit negatives, refuted presuppositions, removal/deprecation, ambiguous identifiers, conflicting text, and multi-part requests. Include unavailable versions and aliases or decorators that make static calls unresolved. Keep entire version-contrast, API/symbol, and question paraphrase groups within one split. Use separate structural and call-shape tasks only where supported.

Each row names its split and group, requested distribution and version, immutable source with verified byte spans, expected relevance grades and facets, and independently justified verdict or label. On negative-answer rows, annotate the explicitly refuted fact and evaluate a replacement procedure separately. Adjudicate conflicts from the source or label the facet unanswerable. Record each correction without overwriting the original judgment.

Before scoring, freeze and publish the manifest digest, dataset and adjudication digests, counts by stratum, SQLite and dependency versions, artifact and policy fingerprints, ranking parameters and work limits, exact metric definitions, commands, and acceptance thresholds. Fit only on the development split. Keep questions and case-level labels private until independent review has finished and disclosure rights have been confirmed.

## Scoring and gates

- Report Recall@5, MRR@10 and graded nDCG@10 for same-version evidence. An unavailable or failed run yields zero on answerable cases. Score retrieval-only separately from accepted evidence. Deduplicate the same anchored byte span.
- Report accepted-evidence precision, coverage, unsupported-evidence acceptance (with both accepted and eligible denominators), abstention precision and recall, partial correctness, and explicit negative and refuted-premise correctness. Human adjudication establishes semantic entailment separately from citation replay and correctness of a generated answer.
- Require zero wrong-version occurrences, successful replay of every accepted citation, zero unexplained operational failures, and no unresolved confirmed release-blocking security defect. For promotion beyond development evidence, require at least one correct acceptance, positive +1/-4 decision utility and at least 90% accepted-evidence precision; also report per-library and per-intent raw counts and Wilson intervals where defined.
- Report static API confusion counts for changes, missed and false breaks, and unknown outcomes. For call sites, score location, qualified symbol, before/after binding verdict, false breaks and unresolved results against the approved written shapes. Do not score runtime or type compatibility as resolved from declaration binding.
- Measure cold and warm retrieval, embedding and reranker stages, local generation, file/occurrence counts, database size, and RSS on a stated machine. Report p50/p95 and sample counts with cache and concurrency conditions.

Competitive comparisons require identical question wording, exact versions, result budgets, and human grading. Record exact common coverage, exclusions, when a service cannot pin the version, all failures, and service-specific limitations; keep intersection and whole-corpus denominators separate. Do not substitute latest-version outputs or use a paid competitor plan for this protocol. No competitive runs have been completed.
