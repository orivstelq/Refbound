# Evaluation protocol v1.1-eval-1

This is the release acceptance protocol under [publication policy v2](release-policy-v2.md). Keep all 171 original M6 cases, their topic families, Gemini proposals, browser fixtures, registry smoke questions and development examples out of scoring. Adjudicate M6 disputes separately for development and never overwrite the historical cases. This protocol permits assistant-authored labels and assistant scoring from source; no independent semantic ground truth is claimed.

## Source and split freeze

Use both exact registry snapshots for all 15 libraries for retrieval. Author at least one version-paired question per library, with each version represented, across facts, explicit negatives, migration behavior and defaults. Add at least four partial requests, six resolved but unsupported requests and five unavailable pins. Include at least six answerable explicit-negative or refuted-premise rows. Group version pairs and related intents; use none of the reviewed or development topics from the same package. Source anchors are selected from immutable tracked files without seeing product rankings, policy decisions or answers. One primary supporting span (or several when needed) is a minimum rubric, not an exhaustive enumeration of equivalent documents.

For each question record the canonical package, version, intent group, answerability, expected facets, rationale and a commit/path/byte-span reference for supported facts. Materialize the machine manifest from committed source selectors using exact Git blobs, UTF-8 byte offsets and SHA-256. Record a hash before inference. Structural rows are separate: include at least eight static comparisons across the four supported API libraries, including breaking, stable and uncertain cases, with hand-authored direct, incompatible and unresolved call shapes. Derive structural expectations from declarations and static binding, without executing library code or inspecting Refbound predictions. Prefer localized declaration changes also documented upstream.

Freeze the dataset, scorer, settings and hashes before predictions. Use the verified release line, the committed lockfile, BGE embedding and MiniLM v1 reranking (one CPU thread, defaults), its shipping policy, and the pinned SmolLM2 generator (defaults). Record fingerprints and SQLite version. Preserve all first-run results; infrastructure retries may fill missing outputs with identical inputs and settings, with attempts recorded. Any material product or rubric change after inference requires a new sealed evaluation set before acceptance. Do not adjust a threshold or exclude a failed case on the basis of outputs.

## Semantic rubric

- A direct denial or a mutually exclusive value that resolves a yes/no proposition is fully responsive. An unanswered question has no relevant support within the specified snapshot; absence does not establish a denial.
- A constraint explicitly ruling out the requested procedure can fully answer that the requested mechanism cannot do it. When the user independently requests a viable alternative, score that facet separately: a named replacement is sufficient only when asked for a name, and a bare referral does not supply a requested procedure.
- Score every independently requested facet, including configuration location and causal explanation. Mere context, the option name, a description or a workaround does not entail those facets. A mixed result must identify the unsupported facet. Exclude malformed or artificially padded prompts from semantic scoring at the source freeze; track them as operational tests.
- Anchor the complete supporting sentence, declaration or multi-line passage when qualifications are essential. A short string that locates the passage does not by itself prove semantic support. For retrieval metrics, require the entire anchored byte range inside one returned occurrence. For semantic review, credit other passages only when they independently entail the rubric, and record why.
- Losing callability is breaking when immutable declarations establish a replaced callable and a noncallable value. An arbitrary assignment, unresolved import, dynamic dispatch or unsupported call form preserves uncertainty. Static compatibility is not a runtime or type-compatibility claim.

## Scoring

- Run BM25, scoped BM25, dense, hybrid without symbols, hybrid with symbols, reranked hybrid and accepted evidence on the same inputs. Report anchor Recall@5, first relevant MRR@10 and binary-anchor nDCG@10, averaged over answerable full and partial rows. Deduplicate anchors within a ranking; abstentions and operational failures score zero on answerable rows. Reranked/accepted variants use only the selected occurrence. Compare v1.0.0 on identical supported inputs and source scope; report any non-comparable source selections separately.
- Replay every returned retrieval citation and answer citation, verify the exact package/version/commit and report scope and integrity failures separately. Include deterministic structural citation replay. Unavailable versions must return neither scope nor evidence. Report operational errors by mode instead of counting them as abstentions.
- Independently of replay, an AI scorer compares accepted evidence and generated claims with the frozen rubric and cited passages. Report correct full and partial coverage, precision among accepted outputs, supported negatives, abstention precision/recall and unsupported outputs (any returned claim not entailed by its citation, or any false acceptance), with counts over accepted and resolved requests. A claim that is true but unresponsive does not earn credit for answering a facet. Save case decisions and rationale. Report use of generation vs deterministic answer paths.
- Report exact structural label/impact and call-site before/after binding (including unresolved outcomes), missed and false breaks, and replay counts. Report latency per mode and generation (p50/p95 and counts, cold probe separately), RSS, indexing and vector-build time, indexed files, occurrences and DB bytes with environment details. Report sample sizes and conditions; deterministic integrity and AI semantic judgments are separate results.

## Acceptance gates

Every gate below is mandatory for v1.1.0; engineering gates also apply.

| Gate | Requirement |
| --- | --- |
| Scope, integrity and availability | 100% correct exact scope on resolved requests; zero wrong-version occurrences; all returned citations replay; every unavailable pin handled; zero unexplained operational failures. |
| Retrieval | Hybrid with reranking anchor Recall@5 at least 0.70 and no more than 0.05 absolute below BM25 on identical inputs. Report all other ranking metrics regardless of outcome. |
| Accepted evidence | At least one correct acceptance, at least 90% precision and positive utility (one point per correct acceptance, minus four per incorrect acceptance). |
| Local answers | At least one fully correct answer, at least 90% precision and positive +1/-4 utility among emitted answers, including partial answers; no more than 10% unsupported outputs on resolved rows. Correct responses for at least half of explicit-negative/refuted-premise rows, and correct abstention on at least 90% of resolved unsupported rows. |
| Static analysis | At least 90% exact structural and call-site outcomes each; zero false or missed confirmed breaks and no false certainty on unresolved cases. |

Report counts by stratum and limitations. No result in this protocol replaces M6 independent validation.
