# v1.1-eval-1 pre-inference freeze

The gates were committed in `72817f8`. The evaluation inputs and deterministic scorer are committed with this record. The measured runtime is the rc1 implementation from `b4c1ecb55e87e7c54ff0737f242dfe6ec25f4986` with the v1.1.0 packaging metadata and the same locked dependencies. The production retrieval, model and static-analysis code is byte-identical to the candidate.

- **Manifest SHA-256:** `d08e4a6090684baf28240d42b5b88e84c1ceee598b08a2ad104cf2318832873d`. The selectors and Git object stores regenerate this byte stream, including blob identity, full-file SHA-256, offsets and source quotes. The manifest contains no machine-specific paths.
- **Documentation:** 45 requests across 15 libraries and 30 snapshots. Thirty are fully answerable, including 15 explicit negatives; four are partial, six ask for evidence outside the resolved scope, and five request unavailable versions. Each gold anchor was checked against an indexed occurrence before scoring. This check used source membership and byte coordinates only.
- **Static:** eight exact before/after comparisons and eight matching written call shapes across Click, Flask, FastAPI and HTTPX. Include required-parameter additions, unchanged calls, a call that already fails to bind, a dependency re-export and dynamic unpacking.
- **Labels:** assistant-authored from immutable upstream docs and declarations. No reviewed Gemini label was reused. The HTTPX held-out topics are cookie placement, URL copying and query-parameter lookup; original M6 HTTPX question families and symbols were checked for overlap. Registry smoke queries, demo topics and authored test fixtures were excluded.
- **Runtime:** default retrieval limits, pinned BGE with batch 8 and one CPU thread, MiniLM v1 with batch 4, one CPU thread, its stock 20-candidate limit and its shipping policy; SmolLM2 local generation with 192 tokens and 60 seconds. Compare ranking at the default top 10. Reranked candidates come from the same trust run as the accepted evidence, before its abstention cutoff.

## Reproduction

Download or create local shallow Git object stores at the registry commits. Place them under `CORPUS` with the repository basename followed by `-` and its tag, except LangChain directories use the complete tag alone. No upstream module is executed. Provision the pinned assets as described in [model setup](../THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts). MiniLM requires entitled, verified local files. Use an empty ignored output directory.

```sh
uv run --locked --offline python probes/v110_eval.py "$CORPUS" > "$WORK/manifest.json"
shasum -a 256 "$WORK/manifest.json"
uv run --locked --offline python probes/registry_smoke.py "$CORPUS" "$WORK/indexes" \
  > "$WORK/indexing.jsonl"
uv run --locked --offline python probes/v110_eval.py "$CORPUS" \
  --manifest "$WORK/manifest.json" \
  --expect d08e4a6090684baf28240d42b5b88e84c1ceee598b08a2ad104cf2318832873d \
  --indexes "$WORK/indexes" --work "$WORK/predictions"
```

Use `--baseline /absolute/path/to/v1.0.0/bin/refbound` instead of `--indexes`, and a separate `--work` directory, for the common-source previous-version comparison. That comparison uses the same full HTTPX Markdown selection for both versions. Case-level predictions and adjudication files remain local. Publication gates are in [v1.1-eval-1](evaluation-v1.1.md#acceptance-gates).
