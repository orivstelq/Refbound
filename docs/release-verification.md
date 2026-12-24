# v1.0.0 release verification

## State and scope

This release packages the existing CLI and read-only MCP server, a static site, and a public demonstration based on recorded development outputs. The starting branch tip was `afcabe79a8dbcebea47a5ef632737c22b2cb3585`, retained locally as `milestone/v1-baseline`. GitHub's `main` started at `aaecdc03f3f27337276093afc9ff0f228700eb8f`. The baseline passed 568 tests. The release does not change model policies, evaluated behavior, or frozen datasets.

The [CI workflow](https://github.com/orivstelq/Refbound/actions/workflows/ci.yml) tests locked Python 3.12.16 on Linux x86-64 and macOS arm64. It runs Ruff, strict Mypy, and Pytest and exercises the installed wheel from outside the checkout. The installed-wheel probe checks version isolation, CLI citation replay, schema 1 initialization and schema 2 migration, static API comparisons, and an official MCP SDK client talking to stdio. The [release assets](https://github.com/orivstelq/Refbound/releases/tag/v1.0.0) carry the wheel, source archive, CycloneDX SBOM, and SHA-256 list.

## Local verification

```sh
uv lock --check
uv sync --locked --offline --python 3.12.16
uv run --locked --offline ruff check .
uv run --locked --offline ruff format --check .
uv run --locked --offline mypy
uv run --locked --offline pytest
git diff --check
```

On Apple M2 arm64, 8 GiB RAM, Python 3.12.16, SQLite 3.54.1, and uv 0.13.14, the real local answer probe ran five development cases in 31.52 s, including fixture setup, vectors, subprocess startup and citation replay. The three runs invoking generation took 9.720, 9.202, and 8.945 s each. The evidence abstention took 0.724 s and the unavailable version took 0.137 s. Maximum resident set size reported by macOS `time -l` was 2,419,032,064 bytes for the command. These timings are single fresh CLI runs with the artifacts already present. The test reproduced three expected synthetic claims and three successful exact-version citation replays, alongside an explicitly unsupported facet and two no-claim outcomes.

`doctor` verified every pinned file for the local embedding (`aa8f8b060edb00e03bfdd08813a2949946c8ba55`), MiniLM (`233902d25c440f23af6f7d6e94d2946bac0bee0a`), and generator (`31b70e2e869a7173562077fd711b654946d38674`) profiles, including expected sizes and SHA-256. The MiniLM v1 policy was compatible, fingerprint `5486b18101cb4c07f1076625543a97bc7adc2fc85006fe156447b4dcd0c45da5`. This run did not use the historical Xenova profile, whose exact distribution rights remain unresolved. [Artifact provenance and licenses](../THIRD_PARTY_NOTICES.md)

The [synthetic lexical probe](development-benchmark.md), with 15 repetitions, measured warm medians of 1.768 ms for BM25, 2.152 ms for scoped BM25, and 2.864 ms for hybrid with deterministic test vectors. It verified 30, 30, and 34 citations respectively and reproduced top-three hits of 6/7, 7/7, and 6/7. These measurements do not assess production embeddings or answer quality.

## Supply chain

The `uv audit --locked` checks for both supported targets found one advisory among 71 pins, Pillow 13.0.0 [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9), and zero adverse statuses. No patch was listed. Refbound does not process images; the affected operation is outside its supported paths. This is a documented reachability decision, with the finding retained in the audit. [Security notes](../SECURITY.md)

License review used locked metadata and installed wheel notices. Runtime libraries remain separate packages. Refbound redistributes its original source, policies and logo under Apache-2.0, and the demo carries the BSD-3-Clause terms for HTTPX excerpts. No model weights, tokenizer files, caches, private reviews, or database files are part of the release or site. [Third-party notices](../THIRD_PARTY_NOTICES.md)

## Demo reproduction

Prepare the [pinned HTTPX object store](upgrade-audit.md#httpx-0272-to-0281) and the local [answer probe's model profiles](../README.md#ask-a-question-and-replay-a-citation). From the checkout:

```sh
work=$(mktemp -d)
/usr/bin/time -l uv run --locked --offline python probes/ask_smoke.py "$work/answers"
uv run --locked --offline python probes/site_demo.py \
  "$httpx_repo" "$work/answers" "$work/recordings.json"
cmp site/recordings.json "$work/recordings.json"
```

The generator builds a fresh index at the two pinned commits and uses the CLI for ranked passages, API audits, direct call-shape checks, and independent citation replay. It publishes only selected verified excerpts, reference metadata, and result fields. The abstention comes from a separate synthetic local model run. The [Pages workflow](https://github.com/orivstelq/Refbound/actions/workflows/pages.yml) publishes static files and their attribution with no paid service or runtime backend. Arbitrary free-text search and arbitrary caller code are provided by the local application rather than simulated on the site.

## Scientific status

[The AI review disposition](review-disposition.md) summarizes 171 preliminary case decisions. The frozen review packet and labels remain intact. Independent human adjudication, attestation, and held-out scoring are pending. The GitHub publication is experimental. Static API compatibility and authenticated citations do not establish runtime compatibility or semantic entailment.
