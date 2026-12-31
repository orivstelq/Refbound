# Testing the 1.3 development branch

The public installation command in the README still installs 1.2.1. For a local trial use a separate Python 3.12 environment and an empty data directory. Review disk capacity before indexing. The reference machine is an 8 GB Apple M2. Keep at least 40 GB free for qualification, prefer more than 45 GB and pause heavy work before 42 GB. Run model benchmarks sequentially.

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

Use BM25 without model files. Prefer hybrid with verified BGE and a materialized index. MiniLM is optional when early rank matters more than latency. On the exposed ten-library regression set, complete anchors by five were 62/70 for lexical, 62/70 for dense, 68/70 for hybrid and 67/70 with MiniLM. Median query times across all 80 positions were 6, 27, 28 and 2734 ms respectively. Focused scoring retained the original parent passages and reached 69/70 at 3173 ms median. This small development comparison does not establish general superiority. A ranked result may be incomplete even when its source bytes verify.

For reproduction use the checks in README and an isolated installation. With the existing verified models and frozen pre-migration fixtures, run **python probes/text_equivalence.py MODEL_ROOT FIXTURES_JSON REFERENCE_NPZ**. The regression probe checks query and document bytes, truncation, logits and ordering. Private fixture archives and model files are excluded from distributions. See the Git repository under docs/research for RB-MCP-4 design and admissions. Local rule generation remains experimental. No stand-alone answer accuracy, coding improvement or external comparison claim follows from these checks.
