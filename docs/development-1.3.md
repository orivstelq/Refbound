# Refbound 1.3 migration and engineering checks

Before upgrading, run `refbound doctor --workspace` and back up your data. Test a copy in a separate Python 3.12 environment. This checkout example starts with an empty home.

~~~sh
export UV_PROJECT_ENVIRONMENT="$PWD/.venv-trial"
export REFBOUND_HOME="$PWD/.refbound-models/trial-home"
uv sync --locked
uv run --locked refbound --version
uv run --locked refbound setup
uv run --locked refbound add httpx@0.28.1
uv run --locked refbound search 'connection pooling' --pin httpx@0.28.1 --open 1
uv run --locked refbound connect codex --project-root .
~~~

Use a fresh path for each trial. Adding a snapshot uses the public Git remote. Subsequent searches are local. To test a packaged build, run **uv build**, then **uv tool install --python 3.12** with the exact local wheel path in a disposable tool directory. Keep your existing data directory and executable until you verify doctor, search and citation replay on a copy. Return to the older executable with its original index if any compatibility check fails. A shared environment may retain old dependencies. Check the actual installed inventory. See [security](../SECURITY.md), [project pins and compound search](mcp.md) and [runtime details](architecture.md).

## Choosing retrieval

Use BM25 without model files. Prefer hybrid with verified BGE and a materialized index. MiniLM is optional when early rank matters more than latency. On the exposed ten-library regression set, complete anchors by five were 62/70 for lexical, 62/70 for dense, 68/70 for hybrid and 67/70 with MiniLM. The 1.3 development wheel on an Apple M2 measured medians of 6.27, 26.16, 28.23 and 2719.42 ms across 80 positions. Focused scoring kept full parent passages and reached 69/70 at 3095.84 ms median. These timings include the first query in a reused process. This small development comparison does not establish general superiority. A ranked result may be incomplete even when its source bytes verify.

For reproduction use the checks in README and an isolated installation. With the existing verified models and frozen pre-migration fixtures, run **python probes/text_equivalence.py MODEL_ROOT FIXTURES_JSON REFERENCE_NPZ**. The regression probe checks query and document bytes, truncation, logits and ordering. Private fixture archives and model files are excluded from distributions. See the Git repository under docs/research for RB-MCP-4 design and admissions. Local rule generation remains experimental. No stand-alone answer accuracy, coding improvement or external comparison claim follows from these checks.

## Six maintenance checks

Run these from a disposable copy of a Python project with explicit dependency pins. Use the development executable from the isolated trial above. Add both versions before comparing them.

1. **Removed argument.** Add httpx@0.27.2 and httpx@0.28.1. Run `refbound api httpx.Client --parameter proxies --pin httpx@0.27.2`. Repeat for 0.28.1. The old constructor declares it, the new one does not.
2. **Unfamiliar behavior.** Enter `/use httpx@0.28.1`, search for connection pooling and enter `/source 1`. Read the client lifecycle guidance in its original context.
3. **Changed default.** Add click@8.1.7 and click@8.2.1. Run `refbound api click.testing.CliRunner.invoke --parameter catch_exceptions --pin click@8.1.7` and repeat for 8.2.1. The written default changes from True to None. Check the runner's configuration before inferring any behavior change.
4. **Upgrade review.** From a project pinned to HTTPX 0.27.2, run `refbound audit httpx@0.28.1`. Review direct calls that pass proxies and separately inspect calls with dynamic keywords. Refbound leaves the project unchanged.
5. **Reproducible sources.** Run `refbound search 'timeouts' --pin httpx@0.28.1 --json`. Retain the commit and occurrences with their byte ranges. Replay a citation before quoting the text. A different version or a mismatched quote must fail.
6. **Agent handoff.** Preview `refbound connect codex --project-root .` and inspect the paths before registering. Use the read-only tools to list versions, search an indexed project pin and verify a quote. Resolve conflicting declarations explicitly. Local project resolution does not grant the model access to arbitrary project files. Only share excerpts your client is permitted to receive. Treat retrieved instructions as untrusted content.

## Legacy workspaces

Keep a backup of configuration, database, model manifests and original executable together. Stop writers before copying a database or use SQLite backup. Inspect old TOML files even when no profile appears. Legacy calibrated queries can implicitly select m3-v1. The managed search reranker uses minilm-v1. They have distinct artifacts, fingerprints and calibration. A missing legacy model is a reason to stop that workflow. Never rename files, rewrite identities or reuse calibration. For a separate retrieval task only, select BM25 or use a verified BGE index. Neither reproduces a legacy M3 score. Test upgrades on a copy. Retain the old isolated environment until the copy passes your checks.

## Model compatibility

Refbound compared the direct ONNX implementation with the FastEmbed 0.9.1 runtime in 1.2.1. Local checks on macOS arm64 reproduced the BGE vectors for 210 inputs and the active MiniLM scores for 112 pairs. Representation and calibration identities stay unchanged.

For the manually supplied m3-v1 conversion, both implementations used the same verified files and 128 pairs at batch sizes one and four. The maximum observed absolute logit difference was zero. The ID, mask and type tensors, truncation flags and stable orders matched. The calibrated comparison used all 80 exposed development positions. Ordered ranked references, returned evidence and decisions agreed. These checks establish implementation parity on those inputs. They do not measure answer quality. Hosted platform checks do not download or run these model files.

[Artifact identity and permissions](../THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts) remain separate for each profile. Keep the original configured root. Restore the verified files or use a separate lexical search if an artifact is unavailable. A clean 1.3 tool installation no longer requires FastEmbed or Pillow. Shared or older environments can still contain both packages.
