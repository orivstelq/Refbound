# CLI reference

See the [1.2 workspace guide](workspace.md) for managed pins, short commands and model-free MCP setup. The explicit index interfaces below remain available.

Run `refbound --help` for global options and `refbound COMMAND --help` for exact arguments. Put `--config`, `--db` and `--model-root` before the command. Explicit flags override the [local TOML settings](refbound.example.toml); paths in TOML resolve relative to the file. Use `uv run --locked --offline refbound` from a locked checkout or the console entry point in an installed environment.

| Command | Purpose |
| --- | --- |
| `demo` | Run the installed offline first query over an isolated sample index. |
| `libraries`, `add` | List the curated registry and add one exact version from a local Git object store. |
| `init`, `list`, `inspect`, `doctor` | Initialize or migrate the SQLite index, list version/commit bindings, verify integrity, and report readiness. |
| `ingest` | Bind an exact version to local committed Git content. Add repeated `--docs` to select files and directory prefixes. |
| `search` | Ranked evidence only. Supply the package, question and exact `--version` or `--lockfile`. Choose `--mode bm25`, `bm25-scoped`, `dense` or the default `hybrid`. Optional `--rerank` uses minilm-v1 on hybrid candidates. Inspect `components`, `occurrences` and the optional reranker score. Scores are relative to their own ranking stage. |
| `query`, `ask`, `verify-citation` | Hybrid sufficiency and generation are experimental.  Retrieve ranked passages, generate a local evidence-backed answer, or replay an exported citation from a file or stdin (`-`). |
| `provision-model`, `build-vectors` | Preview resource requirements with `--plan`, explicitly provision an allowed profile, and build vectors for a single indexed version. [Model restrictions](../THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts) |
| `build-api`, `compare`, `audit`, `check-calls` | Build static Python inventories, compare a symbol, audit a batch, or check written call shapes. No model required. |
| `dependencies`, `audit-repo` | Discover Python dependency metadata and analyze written call sites across a repository. [Workflow and limits](platform.md#audit-an-upgrade-before-merging) |
| `mcp` | Serve the read-only tools on stdio. [MCP guide](mcp.md) |

Most commands emit JSON; `ask --json` and `audit-repo --json` select their structured reports. Keep stdout separate from stderr. Inspect operation-specific verdicts and diagnostics as well as the process exit status. An audit can succeed with identified breaks or missing endpoints. For `check-calls` and `audit-repo`, `0` means the analyzed calls bind on both sides, `3` reports an observed break, and `4` indicates an inconclusive result.

A version request has no fallback. Use `list` to identify available exact releases and their stored commits. A verified citation authenticates a quote and its byte range against that index; it does not certify the meaning inferred from the quote. See [answer generation](ask.md), [batch audits](upgrade-audit.md), and [call-site limits](check-calls.md).

## Focused ranking

In a checkout with an indexed version, materialized vectors and the
`embedding` and `minilm-v1` models already provisioned, run

```sh
uv run --locked --offline refbound --db "$DB" query "$PACKAGE" "$QUESTION" \
  --version "$VERSION" --focused --limit 5
```

This experimental hybrid mode uses MiniLM even if the default reranker
profile differs. It skips the configured evidence policy and cannot be
combined with an explicit policy, diagnostic candidates, retrieval-only
mode or a limit above ten. It never downloads models. Missing artifacts
or a failed scoring pass leave no ranked evidence.

The second pass scores a short region inside each of up to ten verified
occurrences. The result contains the entire scored occurrence. Its
`reranker` fields describe the first pass, including any truncation.
Use `final_rank` for the combined order. The `FOCUSED_RANKING` diagnostic
identifies this mode. `RANKED_CANDIDATES` with `not_assessed` means
you must check whether the passages answer the question. Neither `ask`
nor MCP uses this option. See the [development comparison](v1.1-reasoning-development.md#retrieval).

## Static lookup in the development workspace

After indexing a release, use `refbound api httpx.Client --pin httpx@0.28.1 --parameter timeout` or select that release with `/use httpx@0.28.1` and enter `/api httpx.Client --parameter timeout`. Omit the parameter for the symbol. Add `--json` for the endpoint, static declaration, provenance and diagnostics. The checked endpoint belongs to one exact index binding. These commands require no neural model.

A positive lookup returns PRESENT or DECLARED (exit 0). With a valid request, other lookup outcomes exit 4. ABSENT refers to static export coverage. NOT_DECLARED means no explicit parameter with that name. A variadic keyword argument may still accept it. UNKNOWN, UNAVAILABLE and SIGNATURE_UNKNOWN indicate incomplete information. Invalid input or a missing local pin may instead fail before lookup. A default is a source expression. Refbound never evaluates it. Follow the returned source location and check the surrounding implementation for runtime semantics.

To try focused scoring in a prepared workspace, run `refbound search 'connection pooling' --pin httpx@0.28.1 --focused --limit 5`. It requires the hybrid index and MiniLM. Choose either this option or `--rerank`. The focused limit is ten. Use `--open 1` to inspect the source context. Keep routine searches on hybrid when available.
