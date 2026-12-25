# Refbound v1.1.0 release notes

**Publication status: blocked by answer reliability and comparative evidence.** The published distribution remains the experimental [v1.0.0](https://github.com/orivstelq/Refbound/releases/tag/v1.0.0). See the [final development verification](v1.1-final-development.md), [comparative protocol](v1.1-comparative-protocol.md), and [historical first-run results](evaluation-v1.1-results.md) under [publication policy v2](release-policy-v2.md).

Refbound indexes documentation from local, immutable Git snapshots. v1.1 adds an installed model-free demo, a registry covering 15 libraries and 30 exact versions, RST and MDX source ingestion, and repository-wide dependency upgrade audits. Use `refbound libraries` to see the pinned commits, selected documentation paths and static API coverage. Use `refbound audit-repo` to inspect written call-site compatibility across a repository with before and after declaration citations.

The read-only MCP stdio server adds library discovery, inline dependency declarations and model-free lexical retrieval. The GitHub Pages demo ranks selected HTTPX and Flask documentation in the browser. Upgrade examples on the site are recordings.

CPython 3.12 on macOS arm64 and Linux x86-64 are the release targets. The optional local answer path combines direct extracts with a pinned model for per-facet excerpt selection. Either path can abstain. Citation replay authenticates source and scope; it does not establish semantic entailment. Static inventories can be incomplete and cannot establish runtime or type compatibility. The original M6 protocol and review status are unchanged.

[Quickstart](platform.md) · [MCP](mcp.md) · [Architecture](architecture.md) · [Security](../SECURITY.md)
