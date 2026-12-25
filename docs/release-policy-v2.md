# Publication policy v2

Effective for Refbound v1.1.0. The project owner approved this revision before evaluation inference. The [experimental publication policy](release-readiness.md), original [M6 protocol](evaluation.md), manifests, labels, split, evidence policy and measurements remain historical records. The M6 independent-review gate has not passed. Do not run or promote M6 under this revision.

## Stable software publication

Stable describes supported software behavior and distribution. For v1.1.0 the supported release targets are CPython 3.12 on Linux x86-64 and macOS arm64. Registry coverage is the declared exact versions and source paths; static inventory coverage is narrower. Optional model-assisted outputs are bounded by retrieval coverage and can abstain. Static results describe declarations and recognized call shapes, with uncertainty for unresolved paths.

The release requires all of the following:

1. Locked lint, formatting, strict types, full tests, installed-wheel verification and supported-platform CI on the release commit. Preserve exact-version isolation, fail-closed provenance and existing read-only MCP protections.
2. A clean installation outside the checkout and verification of onboarding, configuration, upgrade, recovery and uninstall. Exercise stdio with the official MCP SDK. List separately any client exercised and any client for which only instructions exist.
3. Reproducible wheel and sdist, hash-locked runtime requirements, CycloneDX SBOM and checksum list. Audit outgoing history and archives for credentials, private data, licensing and unauthorized assets. Document known dependency findings and mitigation or reachability; unresolved release-blocking defects prohibit publication.
4. The [v1.1.0 evaluation gates](evaluation-v1.1.md#acceptance-gates) must pass on the frozen candidate. Publish all measured outcomes with denominators, configuration and limitations, including negative results.
5. Merge by normal GitHub PR with passing checks, build from the verified merge, and publish once under an annotated tag. Verify public asset checksums, clean public installation and the HTTPS Pages site after publication. Do not change previous releases or publish to PyPI under this policy.

## Evaluation assurance

**AI-assisted evaluation** permits source-first assistant-authored labels and AI adjudication alongside deterministic provenance, declaration and replay checks. Report who or what authored labels and scored outputs. Source-byte verification is not evidence of independent relevance or semantic correctness.

**Independent human validation** is a separate assurance level requiring independent source review and its own attestation. It is not a condition of stable software publication under v2. Never imply that assistant judgment satisfies M6 or establishes independent ground truth.
