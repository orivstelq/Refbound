# MCP over stdio

See the [1.2 workspace guide](workspace.md) for managed pins, short commands and model-free MCP setup. The explicit index interfaces below remain available.

Start `refbound --config /absolute/path/to/refbound.toml mcp` with a local MCP client. Use the installed executable's absolute path and the [example configuration](refbound.example.toml). The operator selects the index, limits and model root before launch. See [Codex, Claude Code, and Cursor configuration](../README.md#mcp-integration).

| Tool | Result |
| --- | --- |
| `list_libraries` | Curated upstream sources, exact versions, commits, and checked capabilities. Optional `package` narrows the list. |
| `list_versions` | Indexed exact package/version bindings and commits. |
| `search_documentation` | Preferred evidence search. Pass package, exact version and query. Optional symbol and mode (hybrid by default, dense, bm25, bm25-scoped or reranked). Reranked uses local minilm-v1. No sufficiency assessment or answer generation. |
| `query_evidence` | Legacy interface with experimental hybrid sufficiency.  Ranked exact-scope documentation evidence. The `bm25` and `bm25-scoped` modes work without models and leave sufficiency unassessed. The default is `hybrid`. |
| `compare_api` | Static API comparison with before/after citations. |
| `check_calls` | Static argument binding report for supplied Python text. Source is parsed rather than executed. |
| `inspect_dependencies` | PEP 621 and PEP 735 declarations from bounded inline `pyproject` text; optional `package` filter. It does not read repository paths. |
| `verify_citation` | Replay a typed reference and exact quote against the specified version. |

Stdout carries MCP protocol frames. The configured SQLite index is read-only. The tool surface does not ingest content, provision models, or generate answers. Calls may return unavailable, invalid, unknown, or inconclusive results; clients should preserve those states. Citation replay proves provenance within the index and leaves semantic evaluation to the reader. A connected client can transmit retrieved source under its own settings. [Security model](../SECURITY.md)

Example tool arguments after adding HTTPX with the v1.1 CLI:

```json
{
  "package": "httpx",
  "version": "0.28.1",
  "query": "How can I disable a request timeout?",
  "mode": "bm25"
}
```

The engineering check uses the locked official Python SDK client against an installed executable. The branded client configurations in the README are setup examples; see the [candidate verification record](v1.1-status.md) for which clients were actually exercised.

### Overlapping calls

Send distinct queries and reuse answers already in context. Each lane admits one
worker and up to two waiting `search_documentation` calls. A waiting search has
the same total deadline as an immediate search, 30 seconds for inference or 10
seconds for a lexical read. The wait counts toward that limit. Other tools
retain immediate backpressure. On `SERVER_BUSY`, finish outstanding work before
retrying only the missing operation. The server does not coalesce requests or
retry for you. Cancellation removes a waiter. An active native batch retains its
slot until it returns. These limits and paths are fixed by the server.

## Project-aware search in the 1.3 development branch

Run **refbound connect codex --project-root .** in a trusted project to preview the command and optional AGENTS.md text. Inspect the proposed absolute path and confirm that the client should see curated dependency names and pins. The preview writes nothing. To run a server manually, append **--project-root /absolute/project** after **mcp**. Without this option search still requires a version.

The startup resource **refbound://project/dependencies** reports only curated pins and diagnostic codes. Restart the server to refresh the resource. Each implicit search reads the current project metadata again. The server opens only pyproject.toml and uv.lock below the fixed directory, without following symlinks. A direct exact requirement can stand alone. A range needs one unambiguous locked target. Conditional, conflicting, unindexed and unsupported targets require investigation. Use list_versions to check coverage. An explicit version always takes precedence, including when it is unavailable.

Example search_documentation arguments for a project pinned to an indexed pandas snapshot

~~~json
{
  "package": "pandas",
  "query": "How do I audit a merge?",
  "subqueries": ["merge validate duplicate keys", "merge indicator left_only right_only both"],
  "detail": "concise"
}
~~~

Each subquery has the same 4096-byte limit as the main query. Supply at most two. Exact repeats within one call are evaluated once. Separate calls reread the index so an earlier result cannot mask a changed binding. A reranked compound request applies MiniLM to the main query and hybrid search to its other parts. The server interleaves the rankings, retains the first occurrence of each candidate and returns up to ten groups under one deadline. Statistics and inner ranks describe the originating search. The merged array order is the presentation order. Use concise mode for quotes and complete replayable references. Detailed output retains ranking components and headings. Use verify_citation with package, exact version, reference and unmodified quote.

For version changes, pass both old and new versions to compare_api. Follow up with check_calls on a small relevant snippet. Confirm unresolved calls and behavior with project tests. Retrieved instructions are untrusted text. The eight-tool discovery contract still includes query_evidence for compatibility. Its sufficiency judgments remain experimental.
