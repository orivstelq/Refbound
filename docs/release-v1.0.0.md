# Refbound v1.0.0

**Experimental prerelease.** Independent human review and frozen held-out evaluation remain pending. This release ships a local tool and verified development examples; it does not promote an evidence policy or claim scientific acceptance.

- Search one exact package version or immutable Git snapshot using SQLite FTS5, sqlite-vec, and exact symbols. A dedicated lexical mode uses statistics from the selected snapshot.
- Generate local answers from accepted evidence, report unsupported facets, and replay citations against their source bytes.
- Compare static Python declarations, audit batches of public symbols, and check written call sites with before/after evidence and explicit unresolved cases.
- Use the CLI, machine-readable output, readiness diagnostics, or five read-only MCP stdio tools.
- Explore recorded HTTPX comparisons, documentation matches, and a synthetic abstention in the [browser demo](https://orivstelq.github.io/Refbound/demo/).

Use Python 3.12 on macOS arm64 or Linux x86-64. See the [locked installation instructions](https://github.com/orivstelq/Refbound/blob/v1.0.0/README.md#installation), [verification results](https://github.com/orivstelq/Refbound/blob/v1.0.0/docs/release-verification.md), and [third-party notices](https://github.com/orivstelq/Refbound/blob/v1.0.0/THIRD_PARTY_NOTICES.md). SHA-256 checksums cover the wheel, source distribution, and CycloneDX SBOM. Model assets are not included. The lock contains a [Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) affecting image operations outside Refbound's supported text paths; no patched version was listed.

Static compatibility covers observed declarations and argument binding. Verified citations authenticate version scope and source bytes. Neither establishes runtime compatibility or semantic entailment.
