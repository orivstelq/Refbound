# Refbound specification

Refbound returns version-correct documentation evidence and static Python API compatibility information. A request for a specific version must never silently receive evidence from another version. After dependencies, indexes and model files are provisioned, retrieval runs locally without an LLM, network access or Waybrace. M0 covers design and feasibility.

## Storage

In one SQLite database, identify a snapshot by repository and full immutable Git commit ID. Map canonical package names and PEP 440 versions to snapshots with recorded tag/source provenance. Reject conflicting bindings. Preserve original file bytes and their digest, repo-relative path, heading hierarchy, and a half-open byte span with one-based display lines. Parse Markdown with markdown-it-py. An occurrence binds a clipped original span to a snapshot and content-addressed chunk. Hash exact chunk bytes with SHA-256 and verify equality before deduplication. Membership follows snapshot occurrences, even when versions share a commit or identical text.

Key reusable embeddings by chunk and representation fingerprint. Include upstream model and artifact revisions, digests of weights/tokenizer/config, preprocessing and query/document prefixes, pooling, normalization, dimensions, dtype and distance metric. Keep incompatible representations in separate indexes. FTS5 rows reference snapshot occurrences. Each vec0 row represents one eligible chunk in a snapshot partition for one representation. It maps to that snapshot's occurrences. Reuse computed embeddings for identical bytes. Duplicate index entries across partitions as needed to preserve scope.

Enable foreign keys on each connection. Validate virtual-table row relationships explicitly. Publish snapshot metadata, source occurrences and FTS5 rows in one transaction. Build embeddings separately. Publish each complete representation-specific vector partition and its coverage marker in one transaction. Dense and hybrid retrieval require that coverage for the resolved snapshot. Explicit BM25-only retrieval can use a lexical snapshot before vector activation. Readers see the last committed state. Compute bounded artifacts before the write transaction. Apply numbered schema migrations under a write lock and update the schema version only after validation. Roll back all writes on failure, including index rows and migration state. Reject newer schemas and rebuild incompatible indexes before activation.

## Version resolution

Canonicalize package names and use `packaging.version.Version` and `SpecifierSet`. An explicit exact version wins over environment-derived lock data. Without a pin, accept one exact lock entry compatible with the selected environment, markers, source and dependency groups. Conflicting versions, conflicting sources, or unresolved markers affecting selection yield `VERSION_AMBIGUOUS`. Treat ranges as constraints, never as proof of the installed version. A range without an exact target yields `VERSION_AMBIGUOUS`. An exact prerelease pin or applicable exact prerelease lock is valid. Pass prerelease policy explicitly when checking ranges. Require explicit prerelease intent or an applicable exact lock. Missing pins and unavailable snapshots yield `VERSION_UNAVAILABLE`; invalid or unsupported resolution yields a diagnostic with that verdict. Never infer a version from indexed inventory. No implicit fallback.

## Retrieval

Resolve scope first. Apply the snapshot restriction inside exact-symbol lookup, FTS5 candidate selection and vec0 KNN via an equality constraint on the partition key in the `MATCH`/top-k query. Distance ranking is limited to eligible vectors. Cap query and candidate work. Merge ranked lists by candidate ID using weighted reciprocal rank fusion, `sum(weight / (k + rank))`, with one-based ranks and fixed TOML settings. Stabilize score and cutoff ties using stable candidate IDs; bound tie handling and abstain if the cap prevents a deterministic cutoff. Optionally rerank a bounded prefix with the local cross-encoder. Calibrate sufficiency on labeled data with a frozen configuration and abstain when support is weak.

Before returning evidence, validate its snapshot membership, digest and byte span against the original bytes and derive the quote from that span. Fail closed with a diagnostic on invalid provenance. Return the resolved version and commit, verdict, reason codes, match components and evidence with path, headings, span, quote and citation status.

The experimental CLI option `query --focused` ranks verified documents only. It uses the existing MiniLM hybrid pool, including snapshot-local lexical statistics. Take up to ten parents in contextual order. Score a query-focused view of each parent with the same cross-encoder and order by the arithmetic mean of its parent and focused logits. Break ties in contextual order. Both passes share a time budget. Return the full verified occurrence, preserve the raw parent reranker metadata and report the new position as `final_rank`. This option never evaluates sufficiency or runs a generator.

## Static API comparison

`build-api` explicitly builds an inventory for an existing exact version binding. Read and hash the commit, trees and selected Python blobs through the immutable Git importer. Load only the bounded staged Python files with locked Griffe, with dynamic inspection and external resolution disabled. Record the selected import root and distribution mapping basis. Store original Python source and static declarations in schema 2, separately from Markdown retrieval tables. Migration 002 and initial API publication can commit together. Versions sharing a commit and package may reuse the inventory while retaining separate version scopes.

`compare` independently resolves both exact versions. Report `PRESENT`, `ABSENT`, `UNKNOWN` or `UNAVAILABLE` on each side, and determine absence only within a sufficiently observed static scope. A present declaration can have an unresolved signature. Cite removal using the old definition and the target inventory's absence basis. An absent declaration has no source quote. The API citation format `refbound:a1:` verifies the package, exact version, repository, commit, source path, blob and file digests, symbol and span role, and verbatim bytes. Markdown citations retain `refbound:c1:`.

Structural change labels include `SYMBOL_ADDED`, `SYMBOL_REMOVED`, `SYMBOL_KIND_CHANGED`, `PARAMETER_ADDED`, `PARAMETER_REMOVED`, `PARAMETER_REQUIRED`, `PARAMETER_KIND_CHANGED`, `PARAMETER_ORDER_CHANGED`, `DEFAULT_CHANGED`, `ANNOTATION_CHANGED`, `DEPRECATED`, `UNCHANGED` and `UNKNOWN`. `BREAKING` means the observed public API or a previously allowed call form is lost. `POTENTIALLY_BREAKING` means that argument routing, defaults, annotations, or another observed change may affect callers. `NON_BREAKING` applies to the reported structural change, within the supported observation scope. `UNKNOWN` records a comparison the static inventory could not establish. These labels characterize declarations and accepted call forms. Behavioral and type compatibility are outside the guarantee. Optional lexical migration references are scoped to the original version and reported separately.

## Verdicts

| State | Meaning |
| --- | --- |
| `SUFFICIENT_EVIDENCE` | Validated evidence supports the requested scope and covers the expected facets under calibrated criteria. |
| `PARTIAL_EVIDENCE` | Validated evidence supports some facets. Return missing facets or reason codes. |
| `INSUFFICIENT_EVIDENCE` | The target resolved and the evidence policy found inadequate support, including an empty candidate set. |
| `VERSION_UNAVAILABLE` | No supported exact target or usable snapshot is available. |
| `VERSION_AMBIGUOUS` | The supplied context cannot identify one exact target. |
| `RETRIEVAL_UNAVAILABLE` | An operational failure prevented verification or ranking. The response carries a diagnostic and no accepted evidence. |

Citation integrity verifies quote bytes and provenance. Semantic entailment assesses whether evidence supports a particular claim. A valid citation alone establishes neither entailment nor completeness.

## Local interfaces

The CLI-only `refbound ask PACKAGE QUESTION --version VERSION [--json]` operation uses the same hybrid lookup and policy as `query`. The opt-in lifecycle policy resolves ordinary and either-or status questions across the bounded, verified candidate pool before evidence selection. Use exact identifiers and release order within the requested snapshot. Only sufficient or partial decisions permit answers. Replay accepted occurrences first. Render explicit lifecycle facts directly when the exact subject and status are established, preserving applicable exceptions. A single verified sentence can directly answer a rationale and its paired value when it independently supports each facet. Send remaining supported questions and accepted passages to the configured local generator. Reject the entire generation on invalid output. Resolve each proposed claim's ID against those passages and publish only a responsive excerpt of its cited source. Determine coverage from the surviving claims after deduplication, checking values and rationales independently. The answer may narrow coverage, never expand it. The [answer schema and limits](docs/ask.md) are versioned separately from query, API and MCP payloads.

Use argparse and local TOML configuration for index path, limits and model settings. `refbound query PACKAGE QUESTION [--version VERSION] [--lockfile PATH] [--symbol NAME]` emits the structured response as JSON. `refbound compare PACKAGE FROM TO SYMBOL` emits structural changes and evidence with independent version scopes. `doctor` reports local readiness. Exit 0 for completed lookups, including abstention. Reserve 2 for invalid CLI input and 1 for operational failures. `refbound mcp` serves the official Python SDK over stdio. Paths and trust settings come from operator configuration at startup.

The server advertises read-only tools with strict JSON input schemas. Required arguments appear without `?`. Strings and inline citation objects are bounded. Tool responses carry structured content and equivalent JSON text for clients that consume text.

- `list_libraries({package?})` describes the curated source catalogue independently of what is indexed locally.
- `list_versions({package?, cursor?})` returns `response_schema_version`, `database_schema_version`, up to 50 `versions`, and a nullable `next_cursor`. Entries carry package, version, repository, commit, and documentation and API snapshot status. Inventory does not infer an installed version.
- `query_evidence({package, query, version, symbol?, mode?})` defaults to the CLI hybrid evidence response, including requested and resolved scope, verdict, diagnostics, evidence, decision signals, model and policy fingerprints, and development calibration scope when applied. `bm25` and `bm25-scoped` return model-free ranked candidates with sufficiency unassessed. Accepted evidence carries verified occurrence citations, original channel ranks, reranker score and warnings. Unresolved or insufficient scopes return no accepted evidence. Caller-selected paths, model parameters and candidate diagnostics are unavailable.
- `compare_api({package, from_version, to_version, symbol})` returns the M4 comparison response. Its top-level fields include `schema_version`, `database_schema_version`, `requested_package`, `symbol`, `from`, `to`, `changes` and `diagnostics`. Endpoints independently carry requested version, optional resolved scope, status, completeness, import package, analyzer, symbol, verified evidence, diagnostics, issues and absence basis. Each change carries its label, impact, subject, before and after values, and basis. Structural release comparisons do not run inference.
- `verify_citation({package, version, reference, quote})` accepts inline `refbound:c1:` and `refbound:a1:` reference objects and returns `response_schema_version`, `citation_status` and either a verified `citation` or diagnostics. The tool checks the original version and verbatim bytes without inference.
- `check_calls` compares direct Python call sites with static declarations at two exact endpoints. See the [call-site contract](docs/check-calls.md).
- `inspect_dependencies({pyproject, package?})` reports declarations from inline `pyproject.toml` text without reading paths or invoking a build backend.

The SDK negotiates the MCP wire protocol independently of Refbound's package version. The evidence payload has `response_schema_version` 2 and SQLite `database_schema_version` 1 or 2. Its legacy `schema_version` field remains the SQLite version. A version resolution that stops before opening SQLite keeps the legacy default value 1 in both fields. Comparison has its own response `schema_version` 1. Inventory and citation results use `response_schema_version` 1. The server identity reports the installed Refbound package version. Valid domain outcomes, including version ambiguity, abstention and citation mismatch, are structured results. Invalid tool arguments, readiness failures and work limits produce tool errors. Unknown tools produce an MCP protocol error.

## Evaluation

Use candidate snapshot pairs Pydantic 1.10.15/2.7.4, HTTPX 0.27.2/0.28.1, and FastAPI 0.99.1/0.100.0. Immutable commits and verified repository license texts are in [M0 verification](docs/m0-verification.md). Check per-file notices and linked assets before importing. Keep external licenses separate from project code.

Record one JSONL row per request: `id`, `split` (calibration/held_out), `query`, `package`, `requested_version` (exact string), `answerability` (full/partial/none), `expected_evidence` (list of commit, path, start/end byte, relevance grade 0–3), `relevant_symbols` (qualified names), `expected_verdict`, `breaking_change_labels` (such as removed, signature_changed or behavior_changed). Pair rows by symbol or comparison group when a change spans versions.

Target at least 120 labeled queries for v0.1. Include unchanged text, changed APIs, wrong-version lookalikes, prereleases, absent versions and unanswerable queries. Group by symbol/topic and version contrast to prevent variants crossing splits. Fit fusion, reranking and abstention on calibration. Freeze settings before held-out scoring. Report Recall@5, MRR@10 and nDCG@10 on answerable rows; wrong-version evidence rate and exact quote/provenance integrity across returned evidence; abstention precision/recall and selective accuracy versus coverage. Report p50/p95 retrieval latency, peak memory and database size with hardware, dataset and cache conditions. Zero wrong-version evidence in strict mode is mandatory. Set other numerical targets empirically.

The v1.1 contextual policy can accept a verified subspan of a reranked
occurrence after facet-specific scoring or a bounded constraint check.
The citation always authenticates the complete parent. The answer may
render a documented method name or a direct denial when the corresponding
source relation can be checked again from that parent. See [answer
selection](docs/ask.md#contextual-selection-in-the-v11-development-policy).
