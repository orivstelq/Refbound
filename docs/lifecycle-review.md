# Lifecycle and answer completeness review

The comparison starts at `546b1f3` with the opt-in MiniLM v2 policy. The [v3 candidate](../src/refbound/policies/minilm-v3.json) has fingerprint `351ada1a8c584471f05e30f09ebdba47c0ae36094cc9fb92bace4aec4a4fd8c6`. It changes the decision rules only. The score, overlap and margin thresholds remain 2.0, 0.70 and 0.75. The default, MiniLM v1 and MiniLM v2 policies remain available. [Enable v3 explicitly](ask.md#use-your-own-snapshot) to use the new evidence selection.

## Reproductions and results

The baseline reproduced all three issues before editing. In HTTPX 0.28.1, the original ordinary question ranked the [0.26.0 promise](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L73-L74) first (8.40) and the [0.28.0 removal](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L28) third (3.61). Both citations belong to the right snapshot. Only the later statement establishes the current status. The original policy stopped after the first passage covered the question.

V3 checks the reranked pool before choosing evidence. It verifies release headings against the Markdown and orders explicit notices of the same identifier within a single history. A newer statement below the score floor can prevent a stale answer. It cannot qualify as evidence. Unordered conflicts and unresolved exceptions lead to abstention. Only accepted passages can enter an answer.

| Development probe | At `546b1f3` | Result and reason |
| --- | --- | --- |
| HTTPX 0.28.1, Is the deprecated `proxies` argument still usable? | Still works, removal is future | “The deprecated `proxies` argument has now been removed.” The citation spans `CHANGELOG.md:13–36`, with the statement on line 28. |
| Same question, 0.27.2 | Still works, removal is future | Unchanged. [Line 43](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/CHANGELOG.md#L43) states both facts. |
| HTTPX 0.28.1, Is the `proxies` argument deprecated? | Abstained | Line 28 explicitly identifies the deprecated argument and records its removal. |
| HTTPX 0.28.1, Is the `proxies` argument still supported? | Still works | Abstained. Removal ranked sixth at 1.54. |
| HTTPX 0.28.1, Is the `app=...` shortcut deprecated? | Returned the historical deprecation and alternatives | Abstained. The `app` removal on line 29 ranked third at 1.01. It blocks the old advice without substituting a differently spelled identifier. |
| Lantern 2, What is the default request timeout? Why is the default request timeout 30 seconds? | Complete, value only | Partial. `client.md:1` gives 30 seconds. Only the second question appears in `unsupported`. |
| Lantern 2, Why is the default request timeout 30 seconds? | Complete, value only | Insufficient evidence. No generator call or citation. |

The separate Markdown probe asked “Is the deprecated `cache_dirs` option still available or was it removed?” The source contained “The deprecated `cache_dirs` option was removed. It is still available in compatibility mode.” With a space or newline between sentences, the old policy abstained. A blank line yielded an unconditional removal even though the exception was in the same citation. V3 returned both sentences for all three variants. The regression also checks that “It still works.” without a resolving condition cannot establish either state.

For the positive rationale control, the entire source was “The default request timeout is 30 seconds because longer waits block the worker.” Both the combined question and the why-only question yielded that sentence once. Facets must independently pass grounding before a deduplicated claim can count for both.

## Offline verification

The macOS sandbox denied network access to each CLI process and its children. The existing two-version HTTPX and Lantern indexes and the verified BGE, MiniLM and SmolLM2 files were reused. The generator had a 60-second timeout and a 192-token budget. Lantern retained its original MiniLM v1 policy. HTTPX and the separate Git fixtures used v3.

| Real-model cases | Complete | Partial | Insufficient | Unavailable | Generator calls | Citations replayed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Lantern smoke](ask.md#development-measurements) | 2 | 1 | 1 | 1 | 3 | 3/3 |
| [HTTPX development matrix](answer-grounding.md#manual-review-and-counts) | 10 | 1 | 5 | 1 | 7 | 11/11 |
| Seven review probes above | 3 | 1 | 3 | 0 | 1 | 4/4 |
| Markdown variants and rationale controls | 5 | 0 | 0 | 0 | 2 | 5/5 |

All 23 citations passed `verify-citation` and matched the requested Git versions. I checked each claim against its passage, including the example introductions, exception text and applicable changelog entries. There were zero unsupported claims, wrong-version citations or operational errors across 34 requests. These counts exclude the baseline and timing repeats.

The five Lantern JSON responses matched the saved results exactly. Across the seventeen HTTPX cases, the policy fingerprint changed wherever evaluated. Only the `cert` diagnostic also changed. The exact-subject check resolved the polarity conflict, so `POLARITY_UNRESOLVED` disappeared. The two known false abstentions remain. The `cert` and multipart `app` plus `pool_jitter` margins remain below 0.75. The two shorter lifecycle probes above also lose coverage where removal scores fall below 2.0. No thresholds were retuned.

On the 8 GB Apple M2, nearest-rank p50 and p95 wall times for a fresh `ask` process were 9.14 and 11.67 seconds for Lantern and 3.68 and 62.29 seconds for HTTPX. These timings exclude the separate replay command. Other checks overlapped with this run. The slowest request, setting an individual request timeout, took 11.78 seconds when repeated in isolation. It returned identical JSON and its citation replayed. The 60-second limit applies to the generation worker within a request.

To reproduce, use the [snapshot and replay steps](httpx-ask-review.md#reproduction) with the v3 override for HTTPX. For example, with the provisioned environment and `config` pointing to the HTTPX TOML, run

```sh
/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  "$PWD/.venv/bin/refbound" --config "$config" ask httpx \
  'Is the deprecated `proxies` argument still usable?' --version 0.28.1 --json
```

## Deterministic checks

The focused tests use deterministic model substitutes, Git snapshots and the CLI verifier. All 68 passed. The full locked suite passed 309 tests in 71.45 seconds with Python 3.12.16 and uv 0.13.13. Ruff lint and format checks and strict mypy passed.

```sh
uv sync --locked --python 3.12.16
uv lock --check
uv sync --locked --offline
uv run --locked --offline pytest -q tests/test_ask.py tests/test_grounding.py tests/test_polarity.py
uv run --locked --offline ruff check .
uv run --locked --offline ruff format --check .
uv run --locked --offline mypy --strict
uv run --locked --offline pytest
```

These are development checks. The [independent review gate](evaluation.md) remains closed and no held-out inference ran.
