# Frozen evaluation protocol

**Experimental software.** The original evaluation labels were assistant-authored from pinned source material. Independent human review remains pending. The evidence policy is development-calibrated, and held-out evaluation has not been performed. Citation integrity does not establish semantic entailment. Static API comparison does not establish behavioral compatibility.

This protocol was recorded before examining any held-out predictions. The maintainer authorized experimental publication while deferring independent validation. That publication decision leaves the scientific protocol below, the frozen split, and the policy promotion criteria intact. [Experimental publication policy](release-readiness.md)

## Datasets and approvals

| Split | Synthetic | HTTPX | Total | Review |
| --- | ---: | ---: | ---: | --- |
| Calibration | 50 | 36 | 86 | Pending |
| Held-out retrieval | 35 | 8 | 43 | Pending |
| Structural comparison | 28 | 14 | 42 | Pending |

The [frozen retrieval manifest](../probes/m3-manifest.json) groups related questions to avoid crossing splits. Its canonical calibration digest is `441b10730801257c9db69057968e015a435a82ed2bad8f3ce5f10b1765ad608e` and its held-out digest is `f808dc8840bcfe036d25fb07a3ef905e83dddbbe728e5a26247d913f3d213a4e`. Structural expectations are defined in the [M4 benchmark](../probes/m4_api.py). The private M6 packet ties all 171 cases to source bytes, source hashes and stable review IDs. Unavailable cases have no immutable source endpoint.

Use the source-only packet and instructions to record approve, correct, ambiguous or reject decisions. Return the manifest digest with the reviewer's independent attestation. Keep the original labels intact. Store corrections and adjudications as a separate ledger with reviewer identity, timestamp, reason and supporting references. Freeze the ledger SHA-256, revised dataset digests and the evaluation configuration before any held-out inference. A machine format check does not evaluate reviewer independence or the merits of a correction.

If a real calibration correction changes the fitted policy, create a new versioned artifact from calibration only. Preserve [the M3 baseline](../src/refbound/policies/m3-v1.json). After examining held-out outputs, any change that can affect evaluated behavior requires a new independently reviewed held-out split for an unbiased final estimate.

## Release-candidate settings

- The corpus uses only the reviewed HTTPX commits and original synthetic fixtures. The HTTPX pins are `609df7ecc0f7cb10a1c998aa9c269bba77337c5f` and `26d48e0634e6ee9cdc0533996db289ce4b430177`.
- Retrieval uses strict version partitions, RRF k=60, lexical and dense weight 1.0, symbol weight 1.5, 30 candidates per channel, 10 returned, cutoff tie budget 64, and occurrence limit 3. BM25 weights headings 2:1. Use the authored optional symbol hints when evaluating the applicable variants.
- Rerank 20 candidates with batch size 4 and one CPU thread. The embedding uses batch size 8 and one CPU thread. The policy thresholds are score 2.0, overlap 0.7 and margin 0.75 with the frozen `source-signals-v2` feature and facet rules.
- Embedding fingerprint `4f5c4f8e43017cb4f382d026e4053e48825967f2af200774fe88a35af825b102`.
- Reranker fingerprint `f2754f85f959aacdfc7ae0c3a7f815afd359f33f9470ca9397961fa53c68f9e6`.
- Retrieval configuration fingerprint `b107ae91cbd52ccb693dd30addb81778f0d23e6a75a6c7baedd65cd7ceae96fa`.
- M3 development policy fingerprint `955b983499d075197fa8412c0633c532dc312e23f8524d98704012560d61105d`.
- Static analyzer fingerprint `74eba4b33771c4aeef1fd79eee42e33127ae760f44a9f627f08e7b0e4b23d601`.

## Scoring rules

Run BM25, dense, BM25+dense hybrid, hybrid with exact symbols, hybrid with reranking, and final accepted evidence under abstention on the same reviewed case IDs. Keep the retrieval and accepted-output tables distinct. Keep synthetic and HTTPX results separate, with denominators for each.

- A relevant hit has the exact package, version and commit. A verified occurrence on the specified path must contain the entire adjudicated byte span. For reranked and accepted results, score the occurrence selected by the reranker. Repeated spans count once. Compute mean anchor Recall@5, first relevant MRR@10, and anchor-graded nDCG@10 according to the M3 baseline. Count an abstention as zero hits for an answerable case in the end-to-end accepted results.
- Report wrong-version occurrences over returned occurrences and failed citation verification over all citations. Check accepted and retrieval-only output separately. A valid citation authenticates attribution and bytes within the index. The human judgment establishes relevance and coverage.
- A correct full or partial acceptance must match the reviewed answerability class. Every returned occurrence must support an approved facet, and the union must cover all adjudicated supporting spans. Partial evidence must cover a supported facet and identify another requested facet as unsupported. Full acceptance on a partial case, acceptance on a no-evidence or unavailable case, and unsupported citations or facets count as false acceptance.
- Report correct acceptances over accepted decisions, accepted decisions over eligible resolved queries, selective risk over accepted decisions, and false acceptances over eligible resolved queries. Report unanswerable false acceptances, insufficient-evidence precision and recall, and partial-evidence correctness with explicit denominators. Report unavailable and ambiguous versions separately.
- Count operational failures per variant. Flag scope and verify failures explicitly, with no substitution of nearby versions. A failed answerable run contributes zero to end-to-end recall. It does not count as a correct abstention or disappear from the denominator.
- Compute utility as correct accepted decisions minus four times false accepted decisions. Report cold setup and first query, warm p50/p95 and server peak RSS on the stated hardware. Include 95% Wilson intervals for proportions when defined. Show raw counts when small groups limit interpretation. A zero observed error rate does not establish population risk.
- Structural cases use independently reviewed expected label and impact multisets with exact endpoints. Count false breaking, missed breaking, false removal, unknown, and verified API citations. Unresolved declarations remain unknown. Structural compatibility does not establish type compatibility or behavioral equivalence.

## Acceptance requirements

Independent approval and adjudication are mandatory before scoring. The frozen candidate must have zero wrong-version evidence, all accepted citations must verify, and no unresolved confirmed release-blocking security defect. Require no unexplained operational failures in the release acceptance cases. For promotion of the evidence policy, require at least one correct acceptance, positive +1/-4 utility, at least 90% accepted-evidence precision, and correct fallbacks on the audited unavailable endpoints. Report coverage and partial-evidence outcomes even if these gates pass. The threshold is a candidate decision rule and has no ecosystem-wide interpretation.

[M3 development measurements](m3-verification.md) and [M6 structural and operational results](m6-verification.md) remain distinct from held-out evaluation.

[Preliminary AI review disposition](review-disposition.md) documents proposed adjudication rules. The original labels and manifests remain frozen; the machine ledger does not satisfy the independent review gate.
