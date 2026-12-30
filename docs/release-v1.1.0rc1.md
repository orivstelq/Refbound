# Refbound v1.1.0rc1

This candidate extends local exact-version documentation search to a curated 15-library registry. It adds explicit source selection, bounded reStructuredText ingestion, and replay of the original unrendered source. Use `refbound libraries`, then `refbound add` from a local Git object store.

- `refbound demo` is installed with the wheel and runs an offline, model-free first query. `provision-model --plan` previews pinned artifact sizes and resource requirements.
- `dependencies` and `audit-repo` report local dependency declarations, applicable uv lock or installed metadata, import aliases, and written call-shape incompatibilities across files. API evidence is based on Griffe and is limited to observed static declarations.
- MCP adds curated library discovery, inline dependency declaration inspection, and an optional lexical mode with no model files. An explicit unavailable version receives no substitute evidence.
- The Pages demo ranks free-text queries against selected HTTPX and Flask source passages. Its upgrade examples and abstention are labeled recordings.

The candidate preserves the original evaluation protocol, source-only review packet, development policies and held-out split. An independent qualified human reviewer still needs to adjudicate all original cases and return an attestation. Frozen held-out scoring and the existing promotion criteria remain required before the stable tag. Candidate support is based on engineering checks; citation authenticity and structural compatibility are separate from semantic accuracy and runtime compatibility.

[Installation and audit examples](platform.md) · [Verification and known limits](v1.1-status.md)
