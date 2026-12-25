# CLI reference

Run `refbound --help` for global options and `refbound COMMAND --help` for exact arguments. Put `--config`, `--db` and `--model-root` before the command. Explicit flags override the [local TOML settings](refbound.example.toml); paths in TOML resolve relative to the file. Use `uv run --locked --offline refbound` from a locked checkout or the console entry point in an installed environment.

| Command | Purpose |
| --- | --- |
| `demo` | Run the installed offline first query over an isolated sample index. |
| `libraries`, `add` | List the curated registry and add one exact version from a local Git object store. |
| `init`, `list`, `inspect`, `doctor` | Initialize or migrate the SQLite index, list version/commit bindings, verify integrity, and report readiness. |
| `ingest` | Bind an exact version to local committed Git content. Add repeated `--docs` to select files and directory prefixes. |
| `query`, `ask`, `verify-citation` | Retrieve ranked passages, generate a local evidence-backed answer, or replay an exported citation from a file or stdin (`-`). |
| `provision-model`, `build-vectors` | Preview resource requirements with `--plan`, explicitly provision an allowed profile, and build vectors for a single indexed version. [Model restrictions](../THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts) |
| `build-api`, `compare`, `audit`, `check-calls` | Build static Python inventories, compare a symbol, audit a batch, or check written call shapes. No model required. |
| `dependencies`, `audit-repo` | Discover Python dependency metadata and analyze written call sites across a repository. [Workflow and limits](platform.md#audit-an-upgrade-before-merging) |
| `mcp` | Serve the read-only tools on stdio. [MCP guide](mcp.md) |

Most commands emit JSON; `ask --json` and `audit-repo --json` select their structured reports. Keep stdout separate from stderr. Inspect operation-specific verdicts and diagnostics as well as the process exit status. An audit can succeed with identified breaks or missing endpoints. For `check-calls` and `audit-repo`, `0` means the analyzed calls bind on both sides, `3` reports an observed break, and `4` indicates an inconclusive result.

A version request has no fallback. Use `list` to identify available exact releases and their stored commits. A verified citation authenticates a quote and its byte range against that index; it does not certify the meaning inferred from the quote. See [answer generation](ask.md), [batch audits](upgrade-audit.md), and [call-site limits](check-calls.md).
