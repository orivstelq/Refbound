# v1.1-eval-1 results

The [publication gate](release-policy-v2.md) uses [v1.1-eval-1](evaluation-v1.1.md). The [source selectors, settings and manifest digest](evaluation-v1.1-freeze.md) were sealed before the first inference. This evaluation did not run or amend M6. The runtime is the rc1 implementation at `b4c1ecb55e87e7c54ff0737f242dfe6ec25f4986`, packaged as v1.1.0.

**Release gate failed.** The answer path returned no correct answers to 15 explicit-negative questions and rejected eight generator outputs as invalid. Exact structural outcomes matched 7/8 cases, and exact call-site outcomes matched 3/8. This run also had an evaluator version-spelling defect and two source anchors shared with the public demo corpus. It is a diagnostic record and does not authorize publication.

## Scope and assurance

The set has 45 documentation requests across 15 libraries and 30 pinned snapshots: 15 positive full answers, 15 explicit-negative full answers, four partial requests, six resolved unsupported requests and five unavailable versions. Eight structural cases across four libraries include eight explicit call shapes. An assistant authored the source rubrics before inference. Retrieval scoring and replay are deterministic; separate assistant judgments evaluate the entailment and responsiveness of accepted evidence and generated answers. No Gemini label was reused in this set. See the [Gemini development adjudication](gemini-adjudication-v1.1.md) for those cases.

A post-freeze overlap audit found that both Flask view-response cases anchor passages included in the public browser corpus, even though their prompts are not demo queries. The first-run results retain both cases. This overlap makes the set ineligible as a sealed release acceptance set under the required demo-fixture separation.

First-run record SHA-256: `c133eb72e85bd982b7ac98545b4ad56ac53c86829d93cf7637e0b3cc1632545a`. Separate semantic adjudication SHA-256: `602fb63868134c575e9b5854f34057531f934276973fa1176e39d091ac37c4b2`. Raw predictions, source quotes and the adjudication ledger remain local.

## Retrieval and scope

These are the **original frozen scorer outputs**, averaged over all 34 answerable rows, with a single binary gold anchor per row. Timing columns include 40 resolved calls per mode and exclude only the explicitly unavailable pins from latency.

| Mode | Recall@5 | MRR@10 | nDCG@10 | p50 / p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 26/34 (0.765) | 0.612 | 0.678 | 16.52 / 42.08 |
| Scoped BM25 | 27/34 (0.794) | 0.607 | 0.674 | 18.68 / 45.46 |
| Dense | 29/34 (0.853) | 0.640 | 0.694 | 59.01 / 138.20 |
| Hybrid without symbols | 30/34 (0.882) | 0.694 | 0.741 | 41.85 / 96.24 |
| Hybrid with symbols | 30/34 (0.882) | 0.613 | 0.680 | 45.94 / 105.66 |
| Reranked hybrid | 30/34 (0.882) | 0.677 | 0.735 | 3550.86 / 6065.52 |
| Accepted evidence | 10/34 (0.294) | 0.294 | 0.294 | Same policy run as reranked hybrid |

The probe compared a citation's canonical version key to the display spelling. This rejected equivalent PEP 440 forms: FastAPI `0.100.0` vs `0.100`, Requests `2.31.0` vs `2.31`, and OpenAI `1.0.0` vs `1`. There were 304 spelling flags: 301 across retrieval modes, one in accepted evidence and two in static citations. Three answerable rows could have had their gold hits undercounted. Raw ranking outputs are retained above; the aggregate capture does not contain all ranked references needed to reconstruct corrected ranks. The rankings are diagnostic and are not used to pass the retrieval gate. No inference was repeated.

Every resolved request reported the correct exact commit in every mode (320/320 scope checks); all five unavailable pins returned no scope or evidence in every mode. The independent replay check canonicalizes the requested version and verifies its bound commit and original bytes. It passed for all 2,390 returned documentation and answer citation instances and all 32 static citation instances, including the spelling-flagged references. No actual cross-version evidence was observed.

## Accepted evidence and answers

| Measure | Accepted evidence | Local answers |
| --- | ---: | ---: |
| Correct among emitted decisions | 13/13 | 2/2 |
| Positive full questions answered correctly | 6/15 | 2/15 |
| Explicit negatives answered correctly | 6/15 | 0/15 |
| Partial questions handled correctly | 1/4 | 0/4 |
| Unsupported outputs among resolved requests | 0/40 | 0/40 |
| Correct abstention on unsupported requests | 6/6 | 6/6 |
| Precision of insufficient-evidence abstentions | 6/27 | 6/30 |
| Operational errors | 0/45 | 8/45 |
| +1/−4 utility | +13 | +2 |

The answer path invoked the generator 13 times. Two emitted supported, responsive claims. Eight failed output validation (`INVALID_GENERATION`), and three produced no responsive excerpt after grounding (`UNSUPPORTED_ANSWER`). All 45 rows remain in the results; operational errors are not credited as abstentions. In particular, the two Requests negative cases had sufficient, replayable evidence, but the final answer step emitted no directly responsive excerpt. A source-only check found that the prose responsiveness guard rejects the directly supporting passage because the request's terms `decoding`, `prove` and `succeeded` do not occur in it. The captured diagnostics localize the eight errors to the generation response contract; the raw invalid model strings were not retained. The negative-answer and operational-reliability gates failed despite all emitted claims being supported.

## Static API comparison and call sites

- Exact structural label/impact sets: **7/8**. Both confirmed required-parameter additions were classified as breaking, with zero false or missed structural breaks. Click `ParamType.get_metavar` also emitted `ANNOTATION_CHANGED` for the written change from `Optional[str]` to `str | None`; the frozen expected set did not include this equivalent type spelling change. The mismatch stays in the exact score.
- Exact written call-site findings: **3/8**. Five resolved, explicitly qualified methods were located but returned `unknown` at both endpoints. The binding path accepts functions and class constructors, and excludes declarations classified as methods even when their static declarations are cited. This missed both Click call-site breaks, with no false breaking verdicts. It also missed the known bindings or rejection of three other method calls.
- Both cases intentionally exercising uncertainty (a re-export from a separate dependency and a call with an unknown mapping expansion) stayed unknown. All 32 static citation instances replayed. Findings concern written signature binding, not observed runtime behavior.

## Time, memory and indexing

Apple M2 arm64, 8 GiB RAM, CPython 3.12.16, SQLite 3.54.1, one CPU thread per inference session. Some vector preparation ran concurrently in separate local processes; cases were queried once each with mixed cache conditions. The latency table is a local diagnostic, not an isolated or concurrent-service benchmark. The first resolved query took 12.32 ms in BM25, 37.93 ms in dense, and 3.26 s with reranking and policy. Embeddings for the corpus were already initialized for those measurements.

The 40 resolved local answers took p50/p95 **5.41/25.00 s** end to end. The 13 calls invoking generation took **22.40/28.77 s**. The full run took 1,422.15 s wall clock; the runner process peaked at 1,157,201,920 bytes RSS and the timed process tree reported maximum RSS of 2,608,152,576 bytes.

The 30 lexical snapshots indexed 441 files and 11,163 occurrences in 177.487 summed ingest seconds (median 1.550 s per snapshot). Vector builds computed 6,131 embeddings in 2,340.341 summed seconds across processes with no build errors. The 15 completed databases occupy 107,614,208 bytes. SQLite integrity and foreign-key checks passed for all 15, and partition validation covered 30 exact snapshots and 10,175 vector memberships.

## Same-input previous version comparison

The published v1.0.0 wheel and the v1.1.0 candidate indexed the same complete HTTPX Markdown source at both pins. They returned identical ordered citation references for the two answerable questions and the unavailable pin in both BM25 modes. Recall@5, MRR@10 and nDCG@10 were all 1.00 for those two answerable questions on both versions. The unavailable pin produced no evidence on either version. This comparison does not extrapolate from two HTTPX questions to other libraries or compare generative systems.
