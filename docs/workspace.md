# Refbound 1.2 developer guide

## First five minutes

Use macOS on Apple silicon or Linux x86-64, Git and [uv](https://docs.astral.sh/uv/getting-started/installation/). Install the wheel from the official GitHub release. No PyPI package is designated. uv manages Python 3.12 and the isolated tool environment. If your shell cannot see the command, run `uv tool update-shell` and open a new shell.

```sh
uv tool install --python 3.12 https://github.com/orivstelq/Refbound/releases/download/v1.2.0/refbound-1.2.0-py3-none-any.whl
refbound --version
refbound
```

Inside the workspace try these lines individually.

```text
/catalog
/add httpx@0.28.1
connection pooling
/source 1
/project
/pins
/exit
```

Tab completes a command or pin. Up recalls session history. Ctrl-C cancels the current input or interrupts work. A native operation may take time to return. Ctrl-D exits. History stays in memory. Set NO_COLOR for monochrome, use `refbound --plain` for line input without an editor, or use the one-shot forms. With redirected input, a bare launch only shows orientation. Never feed an untrusted file to the command interpreter.

## Find the exact source

```sh
refbound catalog
refbound add httpx@0.28.1
refbound search "connection pooling"
refbound search "connection pooling" --open 1
refbound search "authentication" --pin httpx@0.28.1 --limit 5 --json
refbound pins
refbound doctor --workspace
```

A successful add selects the pin across sessions. Switch with `refbound use httpx@0.28.1`. The active pin belongs to your workspace and does not follow directory changes. Specify --pin in scripts. Short search selects BM25 without vectors, hybrid after a vector build. Mode bm25-scoped adds scoped terms. BM25 numbers are SQLite ranking scores, lower first. Fusion combines reciprocal ranks and identifiers. MiniLM rescores pairs. Higher fusion and neural scores rank first within their respective runs. These numbers cannot be compared across modes or read as probabilities.

An excerpt is a preview. Expand a rank to replay the citation against stored source, view neighboring lines outside the quoted span and open its immutable GitHub reference. Byte offsets are half open. Replay proves source attribution only. No hit is inconclusive. Unavailable versions fail closed. The [catalog](https://orivstelq.github.io/Refbound/libraries/) lists the exact pins, path subsets, exclusions and licenses. Coverage is deliberately partial, including selected migration guides for scientific libraries. A package license does not automatically cover every asset in a repository. No downloaded corpus is included in the application.

## Review your project

Run from the Python project root. The tool reads static declarations in pyproject.toml, requirements.txt and requirements-dev.txt, exact unambiguous uv.lock metadata, and regular distribution metadata from a single local .venv/lib/python3.x/site-packages. It never invokes the project's Python. Project summaries emphasize curated packages. Unsupported declarations, markers, VCS references, mixed environments and conflicts may require manual selection. `refbound add httpx` resolves a unique metadata pin. It cannot guess a nearby version.

```sh
refbound project
refbound add httpx@0.27.2
refbound add httpx@0.28.1
refbound audit httpx@0.28.1
refbound audit httpx@0.28.1 --from-version 0.27.2 --json
```

The last command explicitly selects the baseline. Check it against the installed project. Both versions need an API inventory. HTTPX, Click, FastAPI and Flask have partial static API coverage. A direct call such as `httpx.Client(proxies=mapping)` no longer binds at 0.28.1. For a single proxy, review the documented `proxy=` parameter. A mapping can need custom mounts and cannot be renamed mechanically. Inspect both declarations and run your application tests. No project files are edited.

Exit 3 indicates an observed break, 4 an inconclusive audit, 0 a successful operation or recognized calls binding on both sides. Invalid requests and operational errors are nonzero. Check skipped files, dynamic values, wrappers and unpacked arguments. The short report abbreviates signatures to parameter names. JSON includes the cited source, full structural changes and unresolved results. Read the [call analysis limits](check-calls.md). Use the [explicit index interface](cli.md) for custom Git sources or other site-packages paths. Existing --db, --config and two-positional search commands retain their original JSON contracts and separate storage.

## Optional local models

```sh
refbound models plan embedding
refbound models install embedding
refbound models build httpx@0.28.1
refbound search "connection pooling" --mode hybrid
refbound models plan minilm-v1
refbound models install minilm-v1
refbound search "connection pooling" --rerank
```

Install only after reviewing the plan. [BGE](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q) uses about 67.2 MB under MIT. [MiniLM](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) uses about 91.7 MB under Apache-2.0. Allow additional space for vectors, temporary files and the environment. Retrieval uses local CPU inference. Reranking can add seconds. No model download is needed for the initial lexical workflow. Answer generation, planning, sufficiency and semantic judgments remain experimental and outside product support.

## Connect an editor or coding agent

After adding a library, preview the relevant configuration. These commands print a proposed command or JSON fragment and never change client settings. Ensure refbound is on the client's PATH and review the printed local paths. Check for an existing server named refbound first. Merge only the missing entry. Do not overwrite a client file.

- `refbound connect codex` prints the stdio command. Check `codex mcp get refbound` after running the reviewed command. See [Codex MCP](https://developers.openai.com/codex/mcp/).
- `refbound connect opencode` targets [OpenCode v2](https://opencode.ai/docs/mcp-servers/). Use a trusted project, review opencode.json and confirm connection with `opencode mcp list`. V2 nests entries under mcp.servers. A written entry alone does not establish a connection.
- `refbound connect claude` is an example for [Claude Code](https://code.claude.com/docs/en/mcp). Review scope and permissions before executing.
- `refbound connect cursor` prints a [Cursor-compatible example](https://cursor.com/docs/context/mcp). Merge the individual server in the appropriate client settings and review trust before enabling it.

The new previews select `mcp --lexical-default`. With this flag only, search_documentation uses BM25 when mode is omitted. Explicit modes and the original MCP invocation are unchanged. Ask for list_versions, search_documentation at an exact pin, then verify_citation with the returned reference and quote. See the [eight read-only tools](mcp.md) for comparisons and call checks. The client can forward excerpts to third parties. Connect only suitable material.

## Updates, removal and recovery

Use `refbound settings` to locate the workspace. The defaults are ~/Library/Application Support/Refbound on macOS and ~/.local/share/refbound on Linux. An absolute private REFBOUND_HOME sets a different root. Keep the root outside the checkout and tool environment. Close clients and writers and back up this directory including SQLite sidecars before upgrading. Keep older custom indexes separate. Never point the managed writer at an arbitrary user database.

- Run `refbound rebuild httpx@0.28.1` to explicitly re-fetch and replace a pin. Rebuild drops that pin's optional vectors. Re-run models build if needed.
- Run `refbound remove httpx@0.28.1 --yes` to delete that snapshot, its static inventory and vector membership. This does not erase independent backups or models.
- Run `refbound doctor --workspace` for the managed database. Plain doctor with an explicit index or redirected legacy output retains the old diagnostic interface. For malformed data, stop using the affected index, preserve it and restore a known-good copy or add the original pins to a fresh REFBOUND_HOME.
- Install a reviewed new wheel with `uv tool install --reinstall --python 3.12 WHEEL_URL`. Verify --version and a known citation. Restore the previous wheel and backup if necessary. `uv tool uninstall refbound` removes only the application. Remove the named client entry separately.
- For tighter supply-chain control, download the five release files together. Check `shasum -a 256 -c SHA256SUMS` and the GitHub release digests before installation. The convenience install resolves transitive dependencies at install time. For locked dependencies use the hashed requirements workflow in the release notes. A checksum list fetched from the same origin is an integrity check, not independent publisher authentication.
