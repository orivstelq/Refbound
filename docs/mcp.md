# MCP over stdio

Start `refbound --config /absolute/path/to/refbound.toml mcp` with a local MCP client. Use the installed executable's absolute path and the [example configuration](refbound.example.toml). The operator selects the index, limits and model root before launch. See [Codex, Claude Code, and Cursor configuration](../README.md#mcp-integration).

| Tool | Result |
| --- | --- |
| `list_versions` | Indexed exact package/version bindings and commits. |
| `query_evidence` | Ranked exact-scope Markdown evidence. `bm25` and `bm25-scoped` work without models. |
| `compare_api` | Static API comparison with before/after citations. |
| `check_calls` | Static argument binding report for supplied Python text. Source is parsed rather than executed. |
| `verify_citation` | Replay a typed reference and exact quote against the specified version. |

Stdout carries MCP protocol frames. The configured SQLite index is read-only. The tool surface does not ingest content, provision models, or generate answers. Calls may return unavailable, invalid, unknown, or inconclusive results; clients should preserve those states. Citation replay proves provenance within the index and leaves semantic evaluation to the reader. A connected client can transmit retrieved source under its own settings. [Security model](../SECURITY.md)
