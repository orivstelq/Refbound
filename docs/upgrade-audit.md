# Audit a Python dependency upgrade

Use `refbound --db INDEX audit PACKAGE FROM TO SYMBOL [SYMBOL ...]` when you already know which public APIs matter to your project. The CLI compares only the supplied symbols. It reads one committed SQLite snapshot, requires no models and never imports the indexed package. The [offline quickstart](../README.md#audit-a-dependency-upgrade) builds an original fixture.

## Automation contract

Supply one distribution name (up to 200 characters), two explicit PEP 440 versions (up to 128 characters each, optionally prefixed by `==`) and 1 to 32 distinct public names. Use the import path for each symbol, which may differ from the distribution name. Names use dotted ASCII Python identifiers up to 512 characters total. Private components are rejected, with exceptions for `__init__` and `__new__`. Ranges and wildcards cannot select a version.

The single JSON report has `schema_version: 1` and a separate `database_schema_version`. `requested` preserves the original arguments. `resolved.from` and `resolved.to` contain the canonical package, indexed version, repository and commit, or null for a missing binding. A bound version can still lack an API inventory.

Each row of `results` follows input order. Its `comparison` is the full matching [single-symbol result](../SPEC.md#static-api-comparison), including endpoint diagnostics, evidence, absence basis and each change's label, subject, impact and basis. Read `status` and `review_reasons` together. The first applicable status wins.

| Status | Meaning |
| --- | --- |
| `INVALID` | A provenance or inventory check failed. Do not accept the failed endpoint. |
| `UNAVAILABLE` | A requested version or its API snapshot is missing. Ingest the exact commit or run `build-api`. |
| `BREAKING` | At least one observed declaration or call form was lost. |
| `UNKNOWN` | Static analysis could not establish at least one part of the comparison. |
| `ABSENT` | Both inventories support absence in this scope. Check the supplied name. |
| `UNCHANGED` | No observed change in the supported declaration shape. |
| `CHANGED` | Other observed changes, including additions and potentially breaking changes. |

`summary.breaking_changes` counts changes. `breaking_symbols` counts affected symbols once. `needs_review` counts rows with any review reason, including partial inventory, unresolved comparison, potential impact, missing data, invalid provenance or absence on both sides. These counts can overlap. A stable declaration in a partial inventory still needs review. A symbol removal requires a present old declaration and a validated target absence. An unknown target cannot prove removal. No status guarantees behavioral or type compatibility.

| Exit | Handling |
| --- | --- |
| 0 | Audit completed. Inspect both breaking and review counts, even when either version was unavailable. |
| 1 | Operational failure. Invalid provenance yields a report with `summary.invalid_symbols`. An unreadable database can fail before a report exists. |
| 2 | Invalid arguments or configuration. Correct the diagnostic on stderr. |

Stdout is reserved for JSON results. For optional migration material, use `compare --migration-docs` separately. Those version-scoped lexical references are retrieval-only, with sufficiency unassessed.

## HTTPX 0.27.2 to 0.28.1

Use the approved local object store as `httpx_repo`. If needed, provision just the [reviewed HTTPX corpus](m2-verification.md#real-corpus-review) outside the checkout before going offline.

```sh
httpx_repo="$(mktemp -d)/httpx.git"
git init --bare "$httpx_repo"
git -C "$httpx_repo" fetch --no-tags --depth=1 https://github.com/encode/httpx.git \
  609df7ecc0f7cb10a1c998aa9c269bba77337c5f 26d48e0634e6ee9cdc0533996db289ce4b430177
```

Run these commands from the repository root after locked installation. The M4 probe builds the API inventories on a copy of the documentation index and creates a separate synthetic index. Skip vector preparation.

```sh
old=609df7ecc0f7cb10a1c998aa9c269bba77337c5f
new=26d48e0634e6ee9cdc0533996db289ce4b430177
work=$(mktemp -d)
index="$work/httpx.sqlite"
uv run --locked --offline refbound --db "$work/input.sqlite" init
for version in 0.27.2 0.28.1; do
  commit=$old
  if [ "$version" = 0.28.1 ]; then commit=$new; fi
  uv run --locked --offline refbound --db "$work/input.sqlite" ingest \
    --repo "$httpx_repo" --repository encode/httpx --ref "$commit" \
    --package httpx --version "$version"
done
uv run --locked --offline python probes/m4_api.py "$work" \
  --httpx-index "$work/input.sqlite" --httpx-repo "$httpx_repo" > "$work/build.json"
uv run --locked --offline refbound --db "$index" audit httpx 0.27.2 0.28.1 \
  httpx.Client httpx.AsyncClient httpx.Timeout httpx.main > "$work/httpx.json"
uv run --locked --offline refbound --db "$index" audit httpx 0.27.2 99.0 \
  httpx.Client > "$work/missing.json"
```

Inspect the changes and export both constructor signatures. Each verifier call must use the citation's original version.

```sh
uv run --locked --offline python - "$work" <<'PY'
import json, sys
from pathlib import Path

work = Path(sys.argv[1])
report = json.loads((work / "httpx.json").read_text())
print(report["summary"])
for result in report["results"]:
    comparison = result["comparison"]
    print(comparison["symbol"], result["status"], result["review_reasons"])
    for change in comparison["changes"]:
        print(change["label"], change["subject"], change["impact"])
client = report["results"][0]["comparison"]
for side in ("from", "to"):
    item = next(c for c in client[side]["evidence"] if c["reference"]["role"] == "signature")
    (work / f"{side}.json").write_text(json.dumps(item))
missing = json.loads((work / "missing.json").read_text())
assert missing["resolved"]["to"] is None
assert missing["results"][0]["status"] == "UNAVAILABLE"
PY
uv run --locked --offline refbound --db "$index" \
  verify-citation httpx --version 0.27.2 "$work/from.json"
uv run --locked --offline refbound --db "$index" \
  verify-citation httpx --version 0.28.1 "$work/to.json"
```

| Symbol | Source check | Observation |
| --- | --- | --- |
| `httpx.Client` | [Old](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/httpx/_client.py#L628-L653) / [new](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/httpx/_client.py#L639-L662) | Removed keyword-only `app` and `proxies`. |
| `httpx.AsyncClient` | [Old](https://github.com/encode/httpx/blob/609df7ecc0f7cb10a1c998aa9c269bba77337c5f/httpx/_client.py#L1375-L1400) / [new](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/httpx/_client.py#L1353-L1376) | Same two removals. |
| `httpx.Timeout` | Both signatures | Structurally unchanged. |
| `httpx.main` | Conditional export | Unknown on both sides. |

An independent AST read of the pinned blobs found neither keyword nor a variadic keyword fallback on either new constructor. The [0.28.0 changelog in the target commit](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/CHANGELOG.md#L28-L29) records both removals. The two `verify` annotation changes have potential impact. The report counts four breaks on two symbols and flags all four for review because both inventories are partial. The 99.0 example retains the old side and reports `VERSION_UNAVAILABLE` without substituting another release. Citation verification establishes attribution and exact bytes.

## Operational smoke measurement

On macOS 27.3 arm64 (Apple M2), Python 3.12.16, SQLite 3.54.1 and uv 0.13.13, the following compared canonical main with this implementation. Use the same `work` directory as above.

```sh
base=d3a679c0b3d13710a781a3c6c1aec6f81da7d767
mkdir "$work/base"
git archive "$base" src | tar -xf - -C "$work/base"
PYTHONDONTWRITEBYTECODE=1 uv run --locked --offline python probes/audit_smoke.py \
  "$work/base/src" "$work"
```

Each list uses the four names in the corresponding README or HTTPX example. The probe times four sequential baseline `python -m refbound ... compare` processes versus one candidate `audit` with `perf_counter`, including startup and stdout capture. It alternates order, records the first sample separately, then takes nearest-rank percentiles over 20 warm rounds per list. Every process is fresh. OS caches were not flushed. JSON comparisons and citation replay run outside the timer.

| Input and command | First (ms) | Warm p50 (ms) | Warm p95 (ms) |
| --- | ---: | ---: | ---: |
| Synthetic, four compares | 620.6 | 567.8 | 628.7 |
| Synthetic, one audit | 156.4 | 126.5 | 135.0 |
| HTTPX, four compares | 566.3 | 562.4 | 594.4 |
| HTTPX, one audit | 130.0 | 129.8 | 140.0 |

All 168 nested comparison payloads matched their baseline counterparts across the two lists and 21 rounds. Repeated reports were byte-identical per index. Checking each list once yielded 0/5 synthetic and 0/18 HTTPX wrong-version or wrong-commit citations, with 0/5 and 0/18 failed verifier replays respectively. No measured list-level latency regressed on this host. These are local CLI smoke checks. They do not measure retrieval quality.

## Independent review handoff

Follow the [source-only packet workflow](m6-verification.md#review-and-evaluation-status) with `httpx_index="$work/input.sqlite"` and the same object store. Keep the packet private. The manifest reproduced `0fb05711c370985f5800a526aa48ac56349423d300c351be834277d94cd6027f`. The blank template exited 1 with all 171 decisions unresolved. An independent reviewer must supply a separate ledger and attestation under the [frozen protocol](evaluation.md). No held-out inference, scoring or policy promotion was performed. The [Xenova licensing boundary](../THIRD_PARTY_NOTICES.md#models-and-tokenizer-artifacts) and disabled reranker downloader remain in place.
