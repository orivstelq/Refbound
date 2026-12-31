# Security requirements

- Treat documents, source, metadata and links as untrusted data. Never execute indexed code. Use Griffe with dynamic inspection disabled. Treat document instructions as content, including when an agent consumes an evidence response.
- Resolve paths within an explicit snapshot root and reject absolute paths, parent traversal, symlink escapes and unsafe archive members. Read immutable Git objects and refuse untrusted hooks, filters and submodules.
- Bind SQL values. Construct FTS syntax from bounded, escaped tokens with an allowlisted grammar. Avoid user-supplied identifiers or SQL fragments.
- Bound file and archive sizes, chunk counts, query sizes, token counts, candidate budgets, concurrency and total computational work. Fail closed when an enforced bound prevents safe resolution.
- Provision models explicitly from pinned revisions and verify artifact digests before loading. Use data-only ONNX and tokenizer artifacts. Disable remote executable model code and use isolated local caches.
- Enable SQLite extension loading only while loading an explicitly trusted bundled extension from a verified path. Disable it immediately afterward. Treat native extensions and model parsers as trusted runtime dependencies requiring updates.
- Disable telemetry. Default to no external generation and no document uploads. Provisioning dependencies and models is an explicit network operation. Retrieval must support offline operation.
- Serve only read-only tools over MCP stdio for curated-library and version inventory, evidence, API comparison, static call checking and inline citation verification. The operator chooses the index, policy and model root before startup. Tool inputs cannot override these paths or provision artifacts. Open SQLite in `mode=ro` with `query_only` enabled. SQLite may maintain WAL coordination sidecars. Keep stdout reserved for protocol messages and send operational logs to stderr.
- Fail closed on unsupported or ambiguous version resolution and invalid evidence provenance. Verify exact snapshot membership and reconstruct quotes from original bytes. Content hashes help with integrity. Delimiters and injection filters cannot establish trust in source instructions or semantic claims.

Report vulnerabilities privately to the maintainers using GitHub private vulnerability reporting if enabled. Avoid public disclosure of exploit details before coordination.

## Local generation

Only the CLI can invoke the explicitly configured generator. A fixed worker verifies the pinned ONNX graph and tokenizer before loading them. It accepts prompts on stdin, scores only the permitted single-token choices and exits. It has no tool interface, shell evaluation, remote inference fallback or executable model code. The parent validates the selections and enforces a wall-clock timeout. The worker shares the operator's OS privileges. The native runtime and model parsers remain trusted dependencies.

Passages, questions and generated claims are untrusted data. Validate the complete structured response before displaying any claim. Escape role markers in prompt data and suppress terminal control characters in displayed text. The JSON citation retains the original quote. Never run generated commands automatically. Warnings and citation checks cannot prove that a statement follows from a source.

## MCP disclosure and resource limits

A local client that can launch or control the server can retrieve evidence from the configured index. Stdio provides process-local transport and no per-user authorization. Read-only tool annotations inform clients. They confer no authorization. A downstream agent can send retrieved source to its model provider under its own configuration. Index material suitable for the intended client and its data handling policy.

The server rejects unknown fields and malformed UTF-8, bounds input frames and tool payloads, and admits one inference operation and one other read operation concurrently. Each lane can hold two validated `search_documentation` waiters in arrival order. Other calls in an occupied lane and searches beyond that bound receive `SERVER_BUSY`. Waiting consumes the original deadline. A timed-out or cancelled operation retains its slot until the current native work returns. The result is discarded, and reranking checks cancellation between native batches. A stalled native library may require the client to terminate the process. Tool descriptions and server identity are fixed. Source text and warnings are returned as data. A valid citation verifies attribution and bytes. It cannot authorize a document instruction or establish semantic entailment.

See the [release audit scope and results](docs/m6-verification.md#security-and-supply-chain). Advisory and pattern scans provide point-in-time coverage. Native runtimes, the installed extension trust root, and the client's handling of retrieved content remain part of the deployment boundary.

## Repository and documentation reads

Repository audits scan a local operator-selected root with bounded non-symlink file reads. They do not import application modules, honor repository tool configuration, expand requirement-file includes, or start a project's Python environment. Installed versions use the operator-selected `.dist-info` metadata. Git-based source ingestion does not check out a repository. A scoped documentation selection excludes Git symlinks and submodule links, and does not render RST directives or MDX components. Browser excerpts are inserted as text, and code examples are recorded data.

## Pillow dependency advisory

FastEmbed 0.9.1 requires Pillow. The 2026-12-25 `uv audit --locked` checks on macOS arm64 and Linux x86-64 both reported [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) against Pillow 13.0.0, with no other findings or adverse project statuses. GitHub lists no fixed version and PyPI's latest release was 13.0.0. Refbound invokes FastEmbed's text embedding and text cross-encoder APIs and has no image-processing entry point. No supported CLI or MCP path calls the affected image-math operations. Removing Pillow while retaining FastEmbed would violate its dependency requirements. The advisory remains applicable to other Python code using the affected Pillow operations in the same environment; this finding is not ignored in the lock audit.

## Engineering distribution dependency review

The locked FastEmbed 0.9.1 package requires Pillow 13.0.0 even for text
embeddings. [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
covers ImageMath integer division and modulo. No patched release was listed
at review. The supported Refbound path passes text to the encoder and
reranker. It does not decode images or evaluate Pillow pixel arithmetic.
This is a scoped reachability assessment, not a fix. Keep the environment
isolated from image-processing applications. Recheck the advisory before
dependency updates and before adding any image input. Retest both platforms
and rebuild the lock, SBOM and distributions after a compatible fix.

## Managed network and local data boundary

The 1.2 add and rebuild actions fetch only catalogued GitHub HTTPS repositories at full commits. A temporary bare repository has no checkout, credential helper, redirects, interactive authentication, recursive submodule fetch or system/global Git configuration. Git receives a restricted environment. The fetch monitor checks a 120-second process deadline, 256 MiB of staging files and 4,096 entries. Polling permits transient overshoot. Extraction enforces separate tree and source limits. Keep sufficient disk available. Do not run as administrator. Use a private application directory, trusted executable PATH and a maintained system Git. A terminal interruption may leave an already committed add, so inspect pins before retrying. Repeated additions are idempotent. Reports and recordings can contain private paths and excerpts. Share only reviewed examples. Client connection previews make no writes or trust decisions.

### Cycle I follow-up

The 2026-12-31 lock audit still reports GHSA-rr9w-vmjp-9cg9. The only path
to Pillow in the universal lock is through FastEmbed. No patched version was
listed. The experimental direct ONNX comparison excluded the unavailable
legacy Xenova weights. Keep FastEmbed and the existing representation
identities until every supported profile passes equivalence checks. No
dependency was removed or advisory suppressed.
