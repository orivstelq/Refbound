# Refbound engineering instructions

- Work only in this repository. Preserve existing changes. Require maintainer authorization before changing repository visibility or publishing a release.
- Keep historical release policies, evaluation labels, splits, manifests and results intact. M6 still requires independent human review before held-out inference. For the owner-authorized engineering-only distribution, follow [E1](docs/engineering-publication.md). For scientific qualification and claims, follow the versioned [publication policy](docs/release-policy-v2.md) and the applicable evaluation protocol before inference or publication.
- A request for a specific version must never silently return evidence from another version. Apply scope before ranking and validate provenance before returning evidence.
- Use Python 3.12, uv and the committed lockfile. Follow the architecture in [SPEC.md](SPEC.md) and security requirements in [SECURITY.md](SECURITY.md).
- Fetch library API documentation with Context7 when changing library integrations. Resolve the library ID first, then query the relevant API. If Context7 is unavailable, record the failure and verify against primary docs or the locked source.
- Keep data flow explicit. Use plain functions and frozen dataclasses when useful. Separate pure algorithms from database and model I/O. Explain invariants in comments. Propagate failures with context.
- Avoid unnecessary abstractions and dependencies. Do not use LangChain, LlamaIndex, FastAPI, Waybrace, Qdrant adapters or other deferred systems.
- Run the checks in [README.md](README.md). Record actual, reproducible measurements. Keep artifacts, datasets, credentials and local configuration out of Git.
- Use Apache-2.0 for original code. Track third-party licenses independently. Use no emojis in code, logs, CLI output or documentation. Use no em dashes or promotional language in the README.
