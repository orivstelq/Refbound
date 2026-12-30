# v1.1 quickstart: local documentation and dependency analysis

From the directory containing the v1.1 wheel and its hash-locked runtime requirements, create an isolated environment. Verified targets are CPython 3.12 on Linux x86-64 and macOS arm64. Use the published v1.0.0 prerelease until the v1.1 release gates pass and its assets are available.

```sh
uv venv --python 3.12.16 .refbound-env
uv pip sync --python .refbound-env/bin/python --require-hashes requirements.txt
uv pip install --no-deps --python .refbound-env/bin/python refbound-1.1.0-py3-none-any.whl
PATH="$PWD/.refbound-env/bin:$PATH"
.refbound-env/bin/refbound demo
```

The demo creates, queries and removes an isolated index of original Lantern documentation. It needs Git and Python, with no external service, committed checkout, model files, or API key. Its JSON includes the resolved version and original source span. It does not assess answerability.

For a venv installation, keep the index outside the venv so it survives replacement of that environment. To uninstall only the application from that venv, run `uv pip uninstall --python .refbound-env/bin/python refbound`. To remove a `uv tool` installation instead, run `uv tool uninstall refbound`. Neither command removes your index, configuration or optional model files.

## Add a curated release

Run `refbound libraries` to see distribution names, release tags and pins, repository identity, source paths, license notices, and the static workflow checked for each library. Example:

```sh
git clone --bare --single-branch --depth 1 --branch 0.27.2 \
  https://github.com/encode/httpx.git httpx-0.27.2.git
git clone --bare --single-branch --depth 1 --branch 0.28.1 \
  https://github.com/encode/httpx.git httpx-0.28.1.git
refbound add httpx --version 0.27.2 --repo httpx-0.27.2.git --api
refbound add httpx --version 0.28.1 --repo httpx-0.28.1.git --api
refbound search httpx "request timeout" --version 0.28.1 --mode bm25 > evidence.json
python3 -c 'import json; e=json.load(open("evidence.json")); print(json.dumps(e["evidence"][0]["occurrences"][0]))' > citation.json
refbound verify-citation httpx --version 0.28.1 citation.json
refbound doctor
```

`add` creates the default database if needed. It reads local Git objects and requires the allowlisted commit even if a Git tag has moved; a missing commit or unlisted version fails. Use `--db` to select a different index. The optional static build runs after documentation ingestion; a failed static build leaves searchable documentation and can be retried.

For your own committed source, use `ingest --docs docs/ --docs CHANGELOG.rst` with `--repo`, `--repository`, `--ref`, `--package` and `--version`. Directory prefixes end in `/`. Markdown, RST, and raw Markdown blocks in MDX are supported for scoped ingestion. Explicit `.txt` files are treated as RST; directory prefixes omit `.txt`. RST and MDX are source views; builds, Sphinx directives, includes, macros, generated references, scripts and notebooks are excluded. Scoped ingestion never follows symlinks or traverses submodules. Use a new index if the same commit already has a different documentation selection in the existing index.

## Audit an upgrade before merging

Run these against the checked-out application before updating its lock, with both documentation and API snapshots indexed as above:

```sh
refbound dependencies . --package httpx
refbound audit-repo httpx 0.28.1 . --import-package httpx --from-version 0.27.2
refbound audit-repo httpx 0.28.1 . --import-package httpx --from-version 0.27.2 --json
```

The audit locates direct imported call sites, including aliases, and reports the path, line, byte column, argument shape judgment, and unique before-and-after declarations. The JSON includes citation references and observed structural changes. Run `verify-citation` with an exported declaration and the matching version. Values of caller expressions are never retained or evaluated.

Pass `--site-packages /path/to/project/.venv/lib/python3.12/site-packages` to read matching `.dist-info` metadata without starting that environment. Where a supported `uv.lock` or selected installed metadata identifies a unique baseline, `--from-version` can be omitted. Supply it when resolution is missing or ambiguous; a different observed installed or locked version is surfaced in the result. PEP 621 requirements, optional dependencies, PEP 735 groups and plain PEP 508 lines in `requirements.txt` and `requirements-dev.txt` are reported as declarations. Arbitrary requirement includes, direct URL contents, dynamic metadata generation and other lockfile formats are outside this contract.

`audit-repo` returns 3 for a known breaking written call, 4 for inconclusive and 0 for the observed calls binding at both endpoints. An upgrade report applies to the scanned, written forms; dynamic attributes, instance-typed receivers, unpacking, import shadowing, generated code, type compatibility and behavior can remain unresolved. Files that fail parsing are listed. Source and work budgets can require scanning a smaller root.

## Local inference and MCP

Preview permitted model downloads and local resource needs with `refbound provision-model PROFILE --plan`. The lexical CLI and MCP mode use neither model files nor an API key. The model manifests and execution settings are described in [model setup](../THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts) and [local answers](ask.md). For an operator-managed search/index pairing, use [MCP stdio setup](mcp.md).
