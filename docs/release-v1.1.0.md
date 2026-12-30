# Refbound v1.1.0 release notes

The [prospective engineering policy](engineering-publication.md) covers ranked evidence and static analysis only. Use `search` or MCP `search_documentation`. MiniLM reranking is optional. No answer-quality or comparative retrieval claim is made.

**Historical scientific qualification remains blocked.** The latest candidate missed
mandatory evidence and answer requirements. See the [three frozen
evaluations](v1.1-qualification-results.md), the [Context7 comparison](v1.1-context7-results.md)
and the [historical first run](evaluation-v1.1-results.md) under
[publication policy v2](release-policy-v2.md). The previous distribution was the experimental [v1.0.0](https://github.com/orivstelq/Refbound/releases/tag/v1.0.0).

Refbound indexes documentation from local, immutable Git snapshots. v1.1 adds an installed model-free demo, a registry covering 15 libraries and 33 exact versions, RST and MDX source ingestion, and repository-wide dependency upgrade audits. Use `refbound libraries` to see the pinned commits, selected documentation paths and static API coverage. Use `refbound audit-repo` to inspect written call-site compatibility across a repository with before and after declaration citations.

The read-only MCP stdio server adds library discovery, inline dependency declarations and model-free lexical retrieval. The GitHub Pages demo ranks selected HTTPX and Flask documentation in the browser. Upgrade examples on the site are recordings.

CPython 3.12 on macOS arm64 and Linux x86-64 are the release targets. The optional local answer path combines direct extracts with a pinned model for per-facet excerpt selection. Either path can abstain. Citation replay authenticates source and scope. Assess semantic support separately. Static inventories can be incomplete and cannot establish runtime or type compatibility. The original M6 protocol and review status are unchanged.

[Quickstart](platform.md) · [MCP](mcp.md) · [Architecture](architecture.md) · [Security](../SECURITY.md)
