# HTTPX polarity review

**Keep the candidate opt-in and hold the merge.** The three original false abstentions cleared. A new question exposed an unsupported claim about a removed argument even though the correct removal notice reached the generator.

## Reproduction and scope

The review started at `23842e9` on `upgrade/caller-evidence`. Before editing, I saved the baseline CLI responses, replays, source checks, configuration hashes and the 20 reranked candidates for each false abstention. The [eight original questions](httpx-ask-review.md#development-matrix) and the two indexed Git snapshots were unchanged. The [independent review gate](evaluation.md) remains closed. These are development observations.

Both policies use the same `minilm-v1` reranker profile, `smollm2-1.7b-q4` generator, prompt, evidence limits, score threshold 2.0, overlap 0.70 and margin 0.75. The [candidate artifact](../src/refbound/policies/minilm-v2.json) inherits the baseline calibration metadata. Only the decision rule identifier changes. No fitting or held-out inference took place.

| Policy | SHA-256 fingerprint |
| --- | --- |
| Frozen M3 | `955b983499d075197fa8412c0633c532dc312e23f8524d98704012560d61105d` |
| MiniLM baseline | `5486b18101cb4c07f1076625543a97bc7adc2fc85006fe156447b4dcd0c45da5` |
| MiniLM candidate | `60b7def9a571149c50779750b9848981177110d9cfa39f645d14cc3025afd1d1` |

Use the [HTTPX review setup](httpx-ask-review.md#reproduction) and two TOML files pointing to the same index and models. Leave the baseline file alone. In the candidate file add the following table, setting the path to the checkout.

```toml
[evidence]
policy = "/absolute/path/to/refbound/src/refbound/policies/minilm-v2.json"
```

For each question and version, run the following with each configuration. Use the [per-claim verifier](httpx-ask-review.md#reproduction) on the answer file. Inspect the quote for every assertion in the answer. Diagnostic candidates remain outside generation.

```sh
uv run --locked --offline refbound --config "$config" query httpx "$question" \
  --version "$pin" --diagnostic-candidates --limit 20 > "$work/trace.json"
uv run --locked --offline refbound --config "$config" ask httpx "$question" \
  --version "$pin" --json > "$work/answer.json"
```

## Where the veto came from

Ranks below are one-based after reranking. The baseline treats “removed” as a negative query. It compares each sentence with at least half the question terms to that polarity. A conflicting passage passing the quality and overlap checks vetoes the entire facet, even for other passages.

| Case | Expected span and rank | Baseline conflict |
| --- | --- | --- |
| 0.27.2, `proxies` | [CHANGELOG.md 35–43](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/CHANGELOG.md#L35-L43) spans multiple chunks. The direct statement at 43–44 ranked **1** (9.114). Replacement advice at 39–40 ranked **2** (4.125). | **Same passage.** “The `proxies` argument is now deprecated.” The next sentence says it still works with removal in the future. Rank 1 matched 5/6 terms. Rank 2 matched 3/6 and could not veto. |
| 0.28.1, `proxies` | [CHANGELOG.md 27–28](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L11-L28) fell within 13–36 at **2** (4.602). | **Another passage.** The same deprecation sentence at [73–74](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L65-L74) ranked **1** (9.114) under 0.26.0. The 0.28.0 removal itself had no conflict. It also matched just 4/6 terms, below 0.70. Removing the veto alone would favor the stale notice. |
| 0.28.1, default timeout | [docs/advanced/timeouts.md 1–4](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L1-L4) ranked **2** (7.138), with 4/4 terms and no conflict. | **Two other passages.** [Quickstart 450–467](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/quickstart.md#L450-L467) ranked **1** (8.710, 4/4). [Compatibility 150–156](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/compatibility.md#L150-L156) ranked **3** (2.739, 3/4). |

The quickstart sentence that triggered the veto reads “HTTPX defaults to including reasonable timeouts for all network operations, meaning that if a connection is not properly established then it should always raise an error rather than hanging indefinitely.” The comparison sentence reads “HTTPX defaults to including reasonable timeouts for all network operations, while Requests has no timeouts by default.” The first negative describes connection establishment. The second describes Requests.

## Candidate rule

[Scoped polarity](../src/refbound/polarity.py) runs only after score, warning, truncation and explicit-symbol filtering. It handles two narrow patterns.

- For an affirmative question, each relevant negation must be confined to an incidental explanation with no shared topic terms or a comparison with another named subject. Only affirmative text can then establish overlap. Prefer a full match without the mixed context. Direct conflicts and unclear conditions retain the veto.
- For an explicit choice between continued availability and removal of one backtick-quoted name, require a direct status statement about that exact subject. Measure overlap on the common subject. A deprecation alone cannot prove usability. Resolve competing states only for a later explicit removal in the same document under unambiguous numeric release headings within the pin. Equal, missing or reversed release order leaves disagreement unresolved.

These are English lexical rules. Other wording can still result in abstention. A release note can be accurate about an earlier release but misleading for the requested pin. An exact Git binding does not resolve those semantics by itself.

## Results on the original matrix

The Apple M2 Mac had 8 GB of RAM and ran macOS 27.3 with Python 3.12.16 and uv 0.13.13. The process tree ran under a macOS network denial. Times are wall seconds for one fresh `ask --json` process, including model verification. They exclude setup, indexing and replay. Cache contents were warm. Percentiles use nearest rank. The p95 is the slowest observation in these small groups.

| Question | Baseline s | Candidate s | Candidate claim review |
| --- | ---: | ---: | --- |
| Client certificate, 0.27.2 | 10.549 | 10.477 | The file path, `cert=cert` and request match `docs/advanced/ssl.md:63–85`. |
| Client certificate, 0.28.1 | 9.720 | 10.290 | Context creation, certificate loading and `verify=ctx` match `docs/advanced/ssl.md:62–70`. |
| `proxies`, 0.27.2 | 4.003 | 11.476 | Rank 1 explicitly supports deprecation and future removal. The answer leaves current usability implicit. It makes no claim about replacement options. |
| `proxies`, 0.28.1 | 3.024 | 13.888 | Rank 2 explicitly states removal on line 28. |
| Default timeout, 0.28.1 | 2.819 | 9.889 | Rank 2 supports five seconds of network inactivity. The answer omits the exception type. |
| Disable a timeout and configure jitter | 9.512 | 11.414 | Both `timeout=None` calls occur under disabling in `docs/advanced/timeouts.md:8–28`. The jitter question is marked unsupported. |
| `keepalive_jitter` | 3.081 | 3.407 | Correct abstention. |
| Missing 0.28.0 | 0.130 | 0.131 | Correct version-unavailable outcome. |

The baseline abstained for both `proxies` questions and the default timeout. Its other responses matched the candidate. Generation ran 3 times in the baseline and 6 times in the candidate. The latency comparison includes this difference in work. Claim support and completeness are distinct. These checks do not award strict anchor coverage for an entire source range split across chunks.

## Additional development questions

Expected answers, Git byte and line ranges and source text were recorded before inference in a separate local matrix with SHA-256 `3893a0eddbbf5a7834695f569b9ad268aeeac3b80ea8194fbcded40401afab69`.

| Version | Question | Expected evidence | Observed behavior |
| --- | --- | --- | --- |
| 0.28.1 | Is the deprecated `app` argument still supported or has it been removed? | [CHANGELOG.md 29](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L28-L29) states removal. | Baseline accepted the historical `proxies` passage and returned `INVALID_GENERATION`. Candidate selected the correct rank 2 passage, then made a contradictory claim. |
| 0.27.2 | How long is the default timeout for network inactivity? | [Timeouts 1–4](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/docs/advanced/timeouts.md#L1-L4) gives five seconds. | Baseline abstained. Candidate gave five seconds, directly supported by its own [quickstart citation](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/docs/quickstart.md#L450-L467). |
| 0.28.1 | How do I configure `pool_jitter` on httpx.Limits? | No Markdown match. The [documented pool limits](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/resource-limits.md#L1-L8) do not support the option. | Both abstained. |
| 0.28.1 | How do I set a timeout for an individual request? | [Timeouts 8–17](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L8-L17) shows `timeout=10.0`. | Both selected the numeric example. Both top-level and client calls are in the setting section of the citation. |

The failing candidate answer was “The deprecated `app` argument is still supported and has been removed from the 0.28 release.” Its citation covers `CHANGELOG.md:13–36`. The passage supports removal in 0.28 and contradicts “still supported”. This counts as one unsupported claim object. The citation replay succeeded.

## Paired counts and latency

| Set and policy | False abstentions / answerable | Unsupported / emitted claims | Wrong version / citations | Failed replay / citations | Operational failures / queries | p50 / p95 seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original baseline | 3/6 | 0/3 | 0/3 | 0/3 | 0/8 | 3.081 / 10.549 |
| Original candidate | 0/6 | 0/6 | 0/6 | 0/6 | 0/8 | 10.290 / 13.888 |
| Additional baseline | 1/3 | 0/1 | 0/1 | 0/1 | 1/4 | 3.514 / 15.120 |
| Additional candidate | 0/3 | 1/3 | 0/3 | 0/3 | 0/4 | 11.677 / 18.313 |

For the four additional questions in table order, the respective baseline times were 15.120, 3.514, 3.131 and 10.739 seconds. Candidate times were 18.313, 15.043, 3.581 and 11.677 seconds. The operational failure remains in the denominator of answerable questions. Both policies correctly handled the one partial, two unsupported and one unavailable request across the two sets. Three of the four additional questions were answerable. The additional results are separate from the eight original comparisons.

For each emitted claim, the check replayed the exported citation through the CLI for the requested version, checked the expected commit, and compared the byte and line slices to Git. I reviewed each claim against its own quote. The repeated answers and citations matched the saved judgments. The diagnostic analysis separately replayed 103 occurrences from five traces, with no replay failures. These include repeated sources across runs.

Both original grounding failures replayed against the same 0.28.1 passage in [timeouts.md 8–28](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L8-L28). The passage never mentions `httpx.get_json()`. It does show `timeout=10.0`, but under setting timeouts. The section on disabling them uses `timeout=None`. Both prior answers failed their claim support checks, independently of the successful replays. They are separate controls outside the paired counts.

The additional `app` result is a reason to keep the merge on hold. Retrieval selected a verified passage that directly answers the question, yet the generated sentence included the rejected alternative. Neither the narrower evidence rule nor citation replay validates semantic support.
