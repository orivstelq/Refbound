# HTTPX answer grounding review

**Keep MiniLM v2 opt-in.** The answer layer now returns the removal notice for `app` in 0.28.1. All 11 claims in the final run matched their cited passages. Two new questions still received false abstentions before the answer layer had any evidence. This development run does not establish readiness to promote the policy or to run held-out inference.

## What failed

I archived the source at `a892041`, then ran the [original eight cases](httpx-ask-review.md#development-matrix), the [next four](polarity-review.md#additional-development-questions) and the five below. I saved the supported facets, worker inputs, worker outputs, complete citations and per-claim replays locally. The following failures each had a valid `S1` citation. The links identify the complete input spans at HTTPX commit `26d48e0634e6ee9cdc0533996db289ce4b430177`.

1. **Contradictory status at `a892041`.** The question was “Is the deprecated `app` argument still supported or has it been removed?” The model received [CHANGELOG.md lines 13–36](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L13-L36). It answered “The deprecated `app` argument is still supported and has been removed from the 0.28 release.” Line 29 says “The deprecated `app` argument has now been removed.” That contradicts “still supported”. The `cert` and `verify` deprecations concern other arguments.
2. **Invented method in an earlier prose trial.** For “How do I disable timeouts for an individual request?” the model received [timeouts.md lines 8–28](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L8-L28). It answered “You can set timeouts for an individual request using the `timeout` parameter in the `httpx.get()` or `httpx.get_json()` methods.” The passage names `httpx.get` and `client.get`. It gives no evidence for `httpx.get_json()` and the claim omits the disabling value.
3. **Wrong example in an earlier selection trial.** The same question and passage were supplied with `Example 1:` and `Example 2:` inserted immediately before the fences in source order. The selected claim was the following block.

```text
# Using the top-level API:
httpx.get('http://example.com/api/v1/example', timeout=10.0)

# Using a client instance:
with httpx.Client() as client:
    client.get("http://example.com/api/v1/example", timeout=10.0)
```

“You can set timeouts” introduces that block. “Or disable timeouts” introduces the second block, with `timeout=None` on both calls. Copying the first block perfectly still gives the wrong procedure.

The baseline already answered the timeout question correctly. I reproduced both older outputs separately by replaying their reconstructed prompts with the pinned worker against the same MiniLM v2 passage. Each matched the archived claim exactly. These two controls are outside the paired counts. The SHA-256 digests of the three input passage strings in order were `709b0f066d433208d6a55f302049840d38e95ea4a883ce1f058fc325cc61044f`, `418af89dbeca6dfb9d82d0c19ddfb2df2bcde7f1e57b1be730b92076eaefb87d` and `8839e3cc853916d948bb4f2e856e3e2749f3265786ff9efb74e82193ff7229d6`. The last two have the same original citation.

## Additional development cases

Before inference I recorded the expected answers and the source paths, line ranges, byte ranges and Git text in a local matrix with SHA-256 `0d3e460878e6068cc6a8ee4d099918a7ecd4fd931a9648d31ffebc99a5f4a0b3`. The cases use 0.28.1 except where marked. A case-insensitive search of that snapshot's Markdown found no `get_json` or `pool.?jitter`. This only establishes a documentation gap.

| Question | Expected evidence | Observed result |
| --- | --- | --- |
| Has the `cert` argument been deprecated? | [CHANGELOG.md 22](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L22) says deprecated with warnings. | Both abstained incorrectly. |
| Is the `app=...` shortcut deprecated? (0.27.2) | [CHANGELOG.md 28](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/CHANGELOG.md#L28) documents deprecation and the two transports. | Baseline emitted JSON with a trailing period, causing `INVALID_GENERATION`. The direct answer retains the deprecation and both alternatives. |
| How do I disable timeouts by default on a client? | [timeouts.md 32–39](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L32-L39) labels `httpx.Client(timeout=None)` as disabling timeouts. | Baseline returned three labeled alternatives. The final answer returns only the disabling line. |
| How do I use `httpx.get_json()` for an individual request? | [timeouts.md 8–28](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L8-L28) documents other calls. | Both abstained correctly. |
| Is the deprecated `app` argument still supported or has it been removed? How do I configure `pool_jitter`? | [CHANGELOG.md 29](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L29) establishes removal only. | Both abstained on the whole question. A partial answer was expected. |

Both false abstentions had zero accepted passages. Score margins were 0.592 for `cert` and 0.277 for the multipart question, below the fixed 0.75 minimum. The `cert` trace also reported a polarity conflict. Neither case invoked the generator. The answer layer cannot recover the passages without changing the retrieval contract.

## Manual review and counts

For each claim I ran [the CLI replay check](httpx-ask-review.md#reproduction), compared the repository, version and commit to the pinned binding and compared both byte and line slices to Git. I judged support from each returned quote. One code block counts as one claim object. A single unsupported assertion fails that object.

| Earlier questions | Final citation and judgment |
| --- | --- |
| Client certificates | In 0.27.2, `docs/advanced/ssl.md:63–85` shows the path, `cert=cert` and request. In 0.28.1, lines 62–70 show context creation, `load_cert_chain`, optional key file or password and `verify=ctx`. Both examples match. |
| `proxies` | In 0.27.2, `CHANGELOG.md:43–44` explicitly says it will still work and that removal is future. In 0.28.1, lines 13–36 state removal on line 28. No replacement claim was added. |
| Default inactivity timeouts | In 0.28.1, `docs/advanced/timeouts.md:1–4` gives the five-second default and `TimeoutException`. In 0.27.2, `docs/quickstart.md:450–467` gives five seconds. The latter answer makes no exception claim. |
| Disable and set a timeout | In 0.28.1, both top-level and client calls match their respective introductions in `docs/advanced/timeouts.md:8–28`. Disabling uses `None`. Setting uses `10.0`. The disabling answer explicitly leaves `timeout_jitter` unsupported. |
| `app` | The returned sentence matches line 29 of the removal passage above. |
| Negative controls | Both runs abstained for `keepalive_jitter` and `pool_jitter` alone. Both reported 0.28.0 unavailable. |

| Measure | Previous 12 at `a892041` | Previous 12 final | Additional 5 at `a892041` | Additional 5 final |
| --- | ---: | ---: | ---: | ---: |
| Complete supported answers / expected full | 6/8 | 8/8 | 1/3 | 2/3 |
| Correct partial answers / expected partial | 1/1 | 1/1 | 0/1 | 0/1 |
| False abstentions / answerable | 0/9 | 0/9 | 2/4 | 2/4 |
| Correct abstentions / unsupported | 2/2 | 2/2 | 1/1 | 1/1 |
| Correct unavailable versions | 1/1 | 1/1 | N/A | N/A |
| Unsupported claims / emitted | 1/9 | 0/9 | 0/1 | 0/2 |
| Replay failures / citations | 0/9 | 0/9 | 0/1 | 0/2 |
| Wrong version / citations | 0/9 | 0/9 | 0/1 | 0/2 |
| Operational failures / requests | 0/12 | 0/12 | 1/5 | 0/5 |

Completeness here requires an explicit answer to the requested behavior. The baseline issued eight sufficient verdicts on the original twelve. Its `app` answer contradicted the passage and its older `proxies` answer left continued usability implicit. Its five-second timeout answered the duration question but omitted the exception type. The final run had ten complete answers, one correct partial answer, three correct abstentions, two false abstentions and one unavailable version across all seventeen requests.

## Reproduction and latency

The same local two-snapshot index (SHA-256 `96f597ea8b4fb4defdb9dad03287d7feaa497ca1533836affd361ea7ec8fad05`), BGE embeddings, MiniLM reranker and SmolLM2 generator served both revisions. I used the [opt-in MiniLM v2 configuration](polarity-review.md#reproduction) with fingerprint `60b7def9a571149c50779750b9848981177110d9cfa39f645d14cc3025afd1d1`, 60-second timeout and 192-token budget. The accepted citations and policy signals matched for all requests. The seven remaining generation calls had identical worker prompts and raw outputs across revisions.

On this 8 GB Apple M2, macOS 27.3, uv 0.13.13 and Python 3.12.16, I ran each CLI request in a fresh process with filesystem caches warm. The macOS sandbox denied network access to the process tree. The [snapshot and CLI steps](httpx-ask-review.md#reproduction) use the same configuration for each version. To repeat an individual request with the locked environment provisioned and the TOML path in `config`, run

```sh
/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  "$PWD/.venv/bin/refbound" --config "$config" ask httpx \
  'Is the deprecated `app` argument still supported or has it been removed?' \
  --version 0.28.1 --json
```

A local timing harness wrapped `query_index` and `generate` with `time.perf_counter()` inside the CLI. Retrieval includes version lookup, search, embedding, reranking and the evidence decision. Generation includes worker startup, artifact verification and decoding. Total time also includes CLI startup, context setup, provenance replay, output checks and timing log writes. Setup and external verification are excluded. Times are seconds, with nearest-rank percentiles over requests for total and retrieval, and over actual calls for generation.

| Set | Calls | Retrieval p50 / p95 | Generation p50 / p95 | Total p50 / p95 |
| --- | ---: | ---: | ---: | ---: |
| Previous 12 at `a892041` | 9 | 2.784 / 3.730 | 7.978 / 12.457 | 10.681 / 15.156 |
| Previous 12 final | 6 | 2.811 / 3.762 | 7.511 / 9.700 | 3.931 / 13.059 |
| Additional 5 at `a892041` | 2 | 3.020 / 3.203 | 5.916 / 10.518 | 3.354 / 12.396 |
| Additional 5 final | 1 | 3.812 / 4.335 | 9.242 / 9.242 | 4.297 / 11.869 |
| All 17 at `a892041` | 11 | 2.874 / 3.730 | 7.978 / 12.457 | 10.259 / 15.156 |
| All 17 final | 7 | 2.894 / 4.335 | 7.632 / 9.700 | 4.297 / 13.059 |

The baseline spent 95.236 seconds in generation and 44.336 in retrieval. Four lifecycle calls accounted for 42.446 seconds of generation. The final run skipped all four and spent 57.384 seconds in generation and 48.479 in retrieval. Wall time summed over the 17 cases fell from 142.533 to 109.673 seconds. The `app` request alone went from 2.473 seconds of retrieval and 12.457 of generation to 2.408 and zero, with total time falling from 15.156 to 2.577 seconds. The improvement comes from calling the worker less often. The seven shared worker calls took longer in aggregate.

I also checked a second run of all 17 questions. The JSON responses were identical, including the two false abstentions. The additional cases informed development, and these small, warm-cache measurements are sensitive to local load. The [independent human review gate](evaluation.md) remains closed. No held-out inference ran.

## Deterministic checks

The focused CLI and grounding tests passed all 42 cases. The full locked suite passed 295 tests in 63.83 seconds. Ruff lint and format checks and strict mypy passed. These checks use synthetic fixtures and do not contribute to the real-model counts above.

```sh
uv lock --check
uv sync --locked --offline
uv run --locked --offline pytest -q tests/test_grounding.py tests/test_ask.py
uv run --locked --offline pytest
uv run --locked --offline ruff check .
uv run --locked --offline ruff format --check .
uv run --locked --offline mypy --strict
```
