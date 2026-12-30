<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/refbound-dark.svg">
  <img src="docs/assets/refbound.svg" width="300" alt="Refbound">
</picture>

Refbound is local-first documentation and dependency intelligence for exact Python package versions. Search committed documentation, replay source citations, and check direct Python call sites before an upgrade.

The [1.1 engineering scope](docs/engineering-publication.md) covers retrieval, evidence inspection and static analysis. Start with `refbound search` or MCP `search_documentation`. Hybrid search combines BGE and FTS5 with identifier matches. Add `--rerank` to score hybrid candidates with MiniLM. Model-free search uses `--mode bm25`.

Answer generation and automated evidence judgments remain experimental. The [original scientific policy](docs/release-policy-v2.md) and its [evaluation protocol](docs/evaluation-v1.1.md) remain unchanged. Scientific qualification failed. On the latest frozen evaluation, Refbound returned a correct answer to 22 of 88 answerable questions. See the [qualification results](docs/v1.1-qualification-results.md), [paired Context7 benchmark](docs/v1.1-context7-results.md), [ten-library development study](docs/v1.1-generalization.md) and [claim verification experiments](docs/v1.1-reasoning-development.md).

[Product site](https://orivstelq.github.io/Refbound/) · [Interactive demo](https://orivstelq.github.io/Refbound/demo/) · [CLI reference](docs/cli.md) · [v1.1 quickstart](docs/platform.md)

## What Refbound solves

When documentation and installed code differ, Refbound resolves each request to one indexed version and immutable Git commit. It validates returned text against its original file and byte span. Compatibility reports identify structural changes and cite the before and after declarations.

## Installation

Use the wheel and accompanying files from the [engineering release](https://github.com/orivstelq/Refbound/releases/tag/v1.1.0) once published. Until then, [v1.0.0](https://github.com/orivstelq/Refbound/releases/tag/v1.0.0) remains an experimental prerelease without the new search command. On macOS arm64 or Linux x86-64, download all listed assets to one directory and run with [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
shasum -a 256 -c SHA256SUMS
uv venv --python 3.12.16 .refbound-env
uv pip sync --python .refbound-env/bin/python --require-hashes requirements.txt
uv pip install --no-deps --python .refbound-env/bin/python refbound-1.1.0-py3-none-any.whl
export PATH="$PWD/.refbound-env/bin:$PATH"
refbound --version
refbound demo
refbound init
refbound doctor
```

`init` creates `refbound.sqlite3` in the current directory. To keep your index elsewhere, specify `--db /path/to/index.sqlite3` before each command, or use `--config` with the [example TOML](docs/refbound.example.toml). If the shell cannot find the installed command, run `uv tool update-shell` and start a new shell.

The v1.1 CLI adds `refbound demo`, a first query over original sample documentation, and `refbound provision-model generator --plan`, which previews size and hardware guidance without downloading. The demo needs neither models nor an API key. See the [v1.1 quickstart and repository audit](docs/platform.md).

### Source checkout

For the checkout-only v1.1.0 probes below, use the matching revision and its locked development environment.

```sh
git clone https://github.com/orivstelq/Refbound.git
cd Refbound
git checkout v1.1.0
uv sync --locked --python 3.12.16
uv run --locked --offline refbound --version
```

## Audit a dependency upgrade

List the public symbols your project uses. After the locked sync, try this offline example from the repository root. It builds two synthetic Git snapshots in a temporary directory, prints the findings and verifies the old declaration. No external corpus, model or API key is needed.

```sh
work=$(mktemp -d)
uv run --locked --offline python probes/m4_api.py "$work" > "$work/fixture.json"
uv run --locked --offline refbound --db "$work/synthetic.sqlite" \
  audit fixture-api-dist 1 2 fixture_api.removed_named fixture_api.stable \
  fixture_api.dynamic.guarded fixture_api.disappears > "$work/audit.json"
uv run --locked --offline python - "$work" <<'PY'
import json, sys
from pathlib import Path

work = Path(sys.argv[1])
report = json.loads((work / "audit.json").read_text())
for row in report["results"]:
    print(row["status"], row["comparison"]["symbol"], row["review_reasons"])
citation = report["results"][0]["comparison"]["from"]["evidence"][0]
(work / "before.json").write_text(json.dumps(citation))
PY
uv run --locked --offline refbound --db "$work/synthetic.sqlite" \
  verify-citation fixture-api-dist --version 1 "$work/before.json"
```

Version 2 removes the `old` keyword from `removed_named` and drops `disappears`. The declaration of `stable` is unchanged. The conditional `guarded` export remains unknown. The verified quote authenticates the old bytes and version. Inspect `$work/audit.json` for both endpoints, including the absence basis for the removal.

Exit 0 means the audit completed, even when it found breaks. Check `summary.breaking_changes` and `summary.needs_review` separately. [Audit statuses, limits and the HTTPX walkthrough](docs/upgrade-audit.md)

## Model-free query example

This synthetic workflow creates two local Git snapshots and a temporary index. It requires no model assets or third-party corpus.

```sh
work=$(mktemp -d)
uv run --locked --offline python probes/m5_mcp.py "$work" --rounds 1
uv run --locked --offline refbound --db "$work/example.sqlite" doctor
uv run --locked --offline refbound --db "$work/example.sqlite" \
  search prism 'prism lamp glow' --version 2 --mode bm25
```

## Experimental answers and citation replay

After installation, run these commands from the checkout. Provisioning downloads about 1.57 GB of [pinned artifacts](THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts) to the ignored `.refbound-models/` directory. Inference runs locally on CPU.

```sh
uv run --locked refbound provision-model embedding
uv run --locked refbound provision-model minilm-v1
uv run --locked refbound provision-model generator
work=$(mktemp -d .refbound-models/ask.XXXXXX)
uv run --locked --offline python probes/ask_smoke.py "$work"
uv run --locked --offline refbound --config "$work/ask.toml" \
  ask lantern 'What is the default request timeout? How many retries?' --version 2
```

The probe creates two Git commits, runs `init`, `ingest` and `build-vectors`, then tests `ask` and `verify-citation`. Its TOML selects the separate `minilm-v1` development profile and the `smollm2-1.7b-q4` generator. Version 1 says 5 seconds. Version 2 says 30 seconds and leaves the retry count unsupported.

Use `--json` for automation. Each claim points to an entry in `citations`. Replay that entry unchanged against the same index and version.

```sh
uv run --locked --offline refbound --config "$work/ask.toml" \
  ask lantern 'What is the default request timeout?' --version 2 --json > "$work/answer.json"
uv run --locked --offline python -c \
  'import json,sys; a=json.load(sys.stdin); print(json.dumps(a["citations"][a["claims"][0]["citation_id"]]))' \
  < "$work/answer.json" | uv run --locked --offline refbound --config "$work/ask.toml" \
  verify-citation lantern --version 2 -
```

Replay checks the version and original quote. Read the passage to judge whether it supports the generated claim. [Index your own snapshot, configure limits and interpret JSON](docs/ask.md)

For questions about deprecated or removed options, quote the exact identifier in backticks. The [MiniLM answer policy](docs/ask.md#use-your-own-snapshot) checks release order before selecting a notice.

## Exact-version evidence query

Once the HTTPX index and pinned model files are prepared, run a hybrid query against one version. The query runs locally on CPU. `provision-model embedding` can download and verify the pinned embedding model. Refbound's Xenova downloader is disabled. If you are entitled to use the pinned reranker artifacts, provide them locally as described in the [model setup and attribution](THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts). Refbound verifies their sizes and SHA-256 digests and fails closed if any file is missing or differs.

```sh
uv run --locked --offline refbound --db "$httpx_index" --model-root "$model_root" \
  search httpx 'How can I disable a timeout for one request?' --version 0.28.1
```

Search returns ranked sources without any judgment of semantic support. Optional reranking is slower and requires the minilm-v1 profile. A missing version returns no evidence. BM25-only and other retrieval-only outputs are ranked candidates with sufficiency unassessed. To check a quote, save a citation object from `evidence[].occurrences[]` or an API endpoint's `evidence` and run the read-only verifier with the original version.

```sh
uv run --locked --offline refbound --db "$httpx_index" \
  verify-citation httpx --version 0.28.1 citation.json
```

The checkout also offers [experimental focused ranking](docs/cli.md#focused-ranking). It uses the existing embedding and MiniLM models and returns full verified passages with sufficiency unassessed.

## Check your call sites

Refbound can check a Python file against two static API snapshots. For example, it identifies an existing call to `httpx.Client(proxies=...)` that binds at 0.27.2 and fails at 0.28.1. The report includes exact declaration citations and preserves uncertainty about dynamic calls. Use the [call-site guide](docs/check-calls.md) to run the CLI or MCP workflow.

```sh
refbound --db "$httpx_index" check-calls httpx 0.27.2 0.28.1 --import-package httpx caller.py
```

The optional `bm25-scoped` search mode uses only the requested snapshot's lexical statistics. This removes a ranking dependency on other indexed releases. It is retrieval-only and builds a bounded scratch FTS index per query. [Development benchmark](docs/development-benchmark.md)

## HTTPX compatibility example

With both API snapshots built from the approved commits, compare `httpx.Client`. Its `app` and `proxies` keywords were removed in the target signature. The same removals are present in `httpx.AsyncClient`. Each side cites its own source. Use `audit` for a batch of up to 32 public names. Structural comparison works without inference models.

```sh
uv run --locked --offline refbound --db "$httpx_index" \
  compare httpx 0.27.2 0.28.1 httpx.Client
uv run --locked --offline refbound --db "$httpx_index" \
  audit httpx 0.27.2 0.28.1 httpx.Client httpx.AsyncClient httpx.Timeout httpx.main
```

## MCP integration

Prefer `search_documentation` for ranked passages. The old `query_evidence` tool retains experimental hybrid sufficiency judgments. The local read-only server exposes version inventory, documentation retrieval, citation replay, API comparison and direct call-site checks over stdio. v1.1 adds curated library discovery and inline dependency declarations. Clients cannot change the configured index or model paths. Copy the [example configuration](docs/refbound.example.toml) to an operator-managed location. Relative paths resolve from that file. See the [tool guide](docs/mcp.md).

```sh
/absolute/path/to/refbound/.venv/bin/refbound --config /absolute/path/to/refbound.toml mcp
```

Codex supports an operator-managed `config.toml`. [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```toml
[mcp_servers.refbound]
command = "/absolute/path/to/refbound/.venv/bin/refbound"
args = ["--config", "/absolute/path/to/refbound.toml", "mcp"]
```

For Claude Code, register the executable in the selected project. [Claude Code stdio configuration](https://code.claude.com/docs/en/mcp#option-3-add-a-local-stdio-server)

```sh
claude mcp add --transport stdio --scope local refbound -- \
  /absolute/path/to/refbound/.venv/bin/refbound --config /absolute/path/to/refbound.toml mcp
```

For Cursor, use the project's `.cursor/mcp.json`. [Cursor MCP configuration](https://cursor.com/guides/coding-agent-mcp)

```json
{
  "mcpServers": {
    "refbound": {
      "command": "/absolute/path/to/refbound/.venv/bin/refbound",
      "args": ["--config", "/absolute/path/to/refbound.toml", "mcp"]
    }
  }
}
```

## Architecture

Immutable Git source enters one SQLite store. FTS5, sqlite-vec and exact symbols rank only within the resolved snapshot. Optional local ONNX inference reranks the resulting evidence candidates. Griffe builds a separate static Python API inventory. Markdown and API references use typed citation formats that preserve original bytes. [Architecture](docs/architecture.md), [Detailed contracts](SPEC.md)

## Reproducible results

The original M6 checks used HTTPX 0.27.2 and 0.28.1 plus synthetic cases. The 42 structural comparisons matched their assistant-authored expectations, and all 101 returned API citations verified. See [M6 measurements](docs/m6-verification.md) and the [v1.1 evaluation results](docs/evaluation-v1.1-results.md), including the gates that blocked stable publication.

## Security and limitations

MCP reads the configured database in read-only mode. A connected coding agent can retrieve indexed content and forward it under its own settings. Source text is untrusted even when its bytes verify. Static inventories can be incomplete. Signature checks establish facts about declarations and accepted call forms. They do not establish behavior, type compatibility, or general semantic entailment. [Security requirements](SECURITY.md), [Engineering policy](docs/engineering-publication.md)

## License

Original code, fixtures, and artwork use [Apache-2.0](LICENSE). Model rights, external corpus attribution and separately installed dependencies are described in [third-party notices](THIRD_PARTY_NOTICES.md). See the [release notes](docs/release-v1.0.0.md) and [contributing guide](CONTRIBUTING.md).
