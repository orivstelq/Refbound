# HTTPX answer review

This development check exercises the CLI on the two [approved HTTPX commits](evaluation.md#release-candidate-settings). It uses the opt-in MiniLM profile and SmolLM2 on CPU. The original policy, splits, labels and model fingerprints are unchanged. The independent review gate remains closed. These observations cannot establish held-out performance.

## Development matrix

Before inference, the local matrix recorded the following questions, expected behavior, commit, source path, line range, byte range and exact Git text. Its SHA-256 was `538e7a2a956a4544a62c47eb5998fd86499175b276c996776601c643a332a12e`. The links identify the same passages without distributing the corpus. Both Markdown trees were searched for `timeout.?jitter|keepalive.?jitter` with case-insensitive extended regex. Neither matched. A missing match only establishes a gap in the documentation.

| Version | Question | Expected result and source | Final result | CLI seconds |
| --- | --- | --- | --- | ---: |
| 0.27.2 | How do I specify client-side certificates on an HTTPX client? | [Pass the certificate path or tuple as `cert`](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/docs/advanced/ssl.md#L61-L77) | Answered | 10.518 |
| 0.28.1 | How do I specify client-side certificates on an HTTPX client? | [Load the certificate chain and pass the context as `verify`](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/ssl.md#L60-L70) | Answered | 9.999 |
| 0.27.2 | Is the deprecated `proxies` argument still usable or has it been removed? | [Still usable, deprecated in favor of `proxy` or `mounts`](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/CHANGELOG.md#L35-L43) | False abstention | 3.926 |
| 0.28.1 | Is the deprecated `proxies` argument still usable or has it been removed? | [Removed in 0.28.0](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L11-L28) | False abstention | 3.046 |
| 0.28.1 | What is the default timeout for network inactivity? | [A TimeoutException after five seconds](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L1-L4) | False abstention | 2.833 |
| 0.28.1 | How do I disable timeouts for an individual request? How do I configure `timeout_jitter`? | [Use `timeout=None`](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L19-L28). [Timeout types](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/timeouts.md#L43-L46) do not document jitter. | Correct partial | 9.268 |
| 0.28.1 | How do I configure `keepalive_jitter` on httpx.Limits? | Abstain. [Resource limits](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/docs/advanced/resource-limits.md#L1-L8) describe different options. | Abstained | 3.129 |
| 0.28.0 | What is the default timeout for network inactivity? | Unavailable. Only 0.27.2 and 0.28.1 were indexed. | Unavailable | 0.129 |

## Findings

Each returned claim went through `verify-citation` using the requested version. The check also compared the source path, commit and byte and line slices to the Git blob. The separate manual check read each example as an answer to its question.

- The 0.27.2 example sets a certificate path, constructs `httpx.Client(cert=cert)` and makes the example request. All three lines appear together in `docs/advanced/ssl.md:63-85`.
- The 0.28.1 example creates an SSL context, loads a certificate chain with the documented optional key file or password, and constructs `httpx.Client(verify=ctx)`. The entire sequence appears in `docs/advanced/ssl.md:62-70`.
- The partial answer sets `timeout=None` on both top-level and client requests. Both calls appear under disabling timeouts in `docs/advanced/timeouts.md:8-28`. The response lists the jitter question as unsupported.

These are semantic judgments on three claim objects. The preflight context includes section headings and related background outside the returned chunks. No frozen anchor score is inferred from these judgments.

| Measure | Original complete run | After fixes |
| --- | ---: | ---: |
| Supported full answers covering the requested behavior | 0/5 | 2/5 |
| Supported but incomplete full answers | 1/5 | 0/5 |
| Correct partial answers | 0/1 | 1/1 |
| False abstentions on full or partial questions | 3/6 | 3/6 |
| Correct unsupported / unavailable outcomes | 1/1 and 1/1 | 1/1 and 1/1 |
| Unsupported claims | 0/1 | 0/3 |
| Wrong-version citations | 0/1 | 0/3 |
| Failed citation replays | 0/1 | 0/3 |
| Operational failures | 2/8 | 0/8 |
| Nearest-rank p50 / p95 seconds over all eight requests | 3.185 / 30.595 | 3.129 / 10.518 |

The initial generator exhausted its budget on the older certificate examples and produced invalid output for the multipart question. The newer answer named the certificate loader but omitted the client configuration. During development, a prompt-only change invented `httpx.get_json()`. A first constrained decoder selected the ten-second example for a request to disable timeouts. Both citations replayed. Both answers failed the grounding check. Across the 13 intermediate debug requests there were seven claim objects, two grounding failures and six operational failures. All seven references verified with the right version. Those trials are separate from the two complete runs. A separate opposite-direction check on setting a timeout returned the documented `timeout=10.0` example in 9.245 seconds, with one verified, supported claim.

The three false abstentions all report `POLARITY_UNRESOLVED`. The policy treats “removed” in an either-or question as negative. The older deprecation notice ranks first even in the newer changelog. The timeout quickstart mentions a connection that is “not properly established” next to the actual default. The sentence-level conflict veto can suppress a direct answer elsewhere. Relaxing it could surface stale guidance. Keep the original decision rules and review changes to coverage separately.

## Reproduction

Use the [locked setup and explicit provisioning](../README.md#ask-a-question-and-replay-a-citation) and the [HTTPX snapshot instructions](m2-verification.md#httpx-text-only-smoke-test) through both vector builds. Skip the example queries. Use the [answer TOML](ask.md#use-your-own-snapshot) with the new database, provisioned model root, `minilm-v1` and `smollm2-1.7b-q4`. Verify both commits with `list` and two published vector versions and three verified models with `doctor` before running the matrix. An early setup check before indexing completed saw two missing vector partitions and six unavailable results. It issued no generation calls and is excluded from the complete runs.

For each row set `question` and `pin` exactly as above, then run from the repository root with the configuration path in `config`.

```sh
uv run --locked --offline refbound --config "$config" ask httpx "$question" \
  --version "$pin" --json > "$work/answer.json"
uv run --locked --offline python - "$config" "$pin" "$work/answer.json" <<'PY'
import json, subprocess, sys
from pathlib import Path

config, pin, path = sys.argv[1:]
answer = json.loads(Path(path).read_text())
for claim in answer["claims"]:
    citation = answer["citations"][claim["citation_id"]]
    raw = subprocess.check_output(
        [sys.executable, "-m", "refbound", "--config", config,
         "verify-citation", "httpx", "--version", pin, "-"],
        input=json.dumps(citation), text=True,
    )
    assert json.loads(raw)["citation"] == citation
    print(claim["text"], citation["reference"], citation["quote"], sep="\n")
PY
```

The review used a fresh source archive, isolated home, uv cache and virtual environment on an 8 GB Apple M2 running macOS 27.3, Python 3.12.16 and uv 0.13.13. After provisioning, macOS sandbox rules denied network access to the process tree. Both snapshots contained 29 Markdown files. There were 596 and 597 distinct chunks respectively, 629 generated embeddings and 564 reused. Each measurement covers one fresh CLI process including model verification, excluding setup and replay. Filesystem caches were warm. The sample is small and the fixes were developed against these questions.
