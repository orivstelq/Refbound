# Markdown, release and rationale checks

## Publication evidence after `ea02424`

The [opt-in MiniLM v3 policy](../src/refbound/policies/minilm-v3.json) uses `lifecycle-v7` with fingerprint `7ffce770e11b63cd7098f089a14f0913de7860424d2f1d37884df220ccaa2401`. Use the [current policy file](ask.md#use-your-own-snapshot) with the same index and reranker. The score, overlap and margin floors remain 2.0, 0.70 and 0.75.

On `ea02424` all five cases below returned “The deprecated `max_pending` option was removed.” Every citation replayed. The classifier treated an unrecognized annotation as confirmation of the release number. Even adding a period to `not yet released` changed the answer.

For the four mixed cases, replace line 3 in the [version 2 fixture](#reproduce-the-ranking) with `## ` followed by the title below. For the standalone case, put only the indicated heading on line 1 and the removal sentence on line 3, separated by a blank line. Commit each variant separately, rebuild its index and use the same question and commands. The [CLI regressions](../tests/test_ask.py) exercise all five inputs and compare cited headings with the original Markdown.

| Heading | Removal score | Answer at `ea02424` | Answer with `lifecycle-v7` |
| --- | ---: | --- | --- |
| `Release 2.0: not yet released.` alone | 7.28463 | Removed, line 3 | Insufficient evidence |
| `Release 2.0: not yet released.` | 6.55976 | Removed, line 7 | Still usable, line 11 |
| `Release 2.0: planned for next month` | 6.00337 | Removed, line 7 | Still usable, line 11 |
| `Release 2.0: release status uncertain` | 5.92136 | Removed, line 7 | Insufficient evidence |
| `Release 2.0: or a later release` | 6.15473 | Removed, line 7 | Insufficient evidence |

The earlier continued-use notice still ranked first at 8.61706 in each mixed case. The [heading rules](ask.md#release-headings) exclude planned changes. An unresolved removal can prevent carrying older advice forward, even when it ranks below the score floor. The [policy regressions](../tests/test_polarity.py) also cover an unrelated identifier, an identical earlier statement, calendar dates, published labels, version components and Markdown code spans.

### Offline checks for lifecycle-v7

I ran the CLI with networking denied and the existing BGE, MiniLM and SmolLM2 files. The eight comparison cases used fresh Git snapshots and indexes. Their rankings and scores matched the baseline to five decimal places. Only the five answers above changed. The other 14 new cases covered dates, publication labels, Markdown, future versions, released siblings and uncertainty. None of these 22 cases called the generator.

| Development requests | Complete | Partial | Insufficient | Version unavailable | Operational errors | Citations replayed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Publication checks, 22 | 13 | 0 | 9 | 0 | 0 | 13/13 |
| Earlier heading checks, 44 | 33 | 0 | 11 | 0 | 0 | 33/33 |
| Earlier review and smoke cases, 128 | 68 | 16 | 41 | 3 | 0 | 84/84 |
| Total, 194 | 114 | 16 | 61 | 3 | 0 | 130/130 |

Counts exclude the baseline, repeat runs, deliberate worker faults and a separate fresh Lantern index. Each replay matched the exact package version, commit, path, bytes and lines. The verifier rejected all 20 wrong-version attempts. The 22 Lantern and HTTPX smoke responses matched their recorded JSON apart from the policy fingerprint. The four [score and margin limitations](lifecycle-review.md#offline-verification) remain.

On macOS arm64 with Python 3.12.16 and uv 0.13.13, the focused suite passed 339 tests and the full locked suite passed 568. Ruff lint, formatting and strict mypy passed. The frozen split remains subject to the [independent review gate](evaluation.md).

## Heading classification after `5fe9601`

At `ea02424` the opt-in MiniLM v3 policy used `lifecycle-v6` with fingerprint `518c7e498692609657bd6132ce1ff1beb0f7f96131cb47f46175aaceb9ca7579`. The score, overlap and margin floors were 2.0, 0.70 and 0.75.

I reproduced three incorrect continued-use answers on `5fe9601`. In the [version 2 fixture](#reproduce-the-ranking), replace the title on line 5 and rebuild the index for each variant. The earlier deprecation ranked first at 8.61706 in every run. The removal ranked second. Both entries cleared the score floor, but v5 interpreted part of a feature name as a publication label and excluded the removal. All three incorrect answers had replayable citations.

| Line 5 title | Removal score | Answer at `5fe9601` | Answer with `lifecycle-v6` |
| --- | ---: | --- | --- |
| `` Request states: `pending`, `running`, `done` `` | 6.23562 | Still usable, line 11 | Removed, line 7 |
| `Request states (pending, running, done)` | 6.51514 | Still usable, line 11 | Removed, line 7 |
| `` Request queues: `pending()` `` | 6.19012 | Still usable, line 11 | Removed, line 7 |
| `` Request states: `queued`, `running`, `done` `` | 6.19849 | Removed, line 7 | Removed, line 7 |
| `Pending requests` | 6.43724 | Removed, line 7 | Removed, line 7 |

The [heading rules](ask.md#release-headings) keep these feature titles under 2.0. In the [paired CLI tests](../tests/test_ask.py), `` Release 2.0 (`pending`) `` keeps the removal, while `Release 2.0 (pending)` and `2.0 (not yet released, subject to change)` exclude it. A released sibling can establish status independently. A conflicting notice under `Changes from 1.0 to 3.0 (pending)` causes abstention.

### Offline checks for lifecycle-v6

These development requests used the existing BGE, MiniLM and SmolLM2 files with networking denied. Counts include separate versions and policies. They exclude baseline comparisons, repeat checks, injected failures and the fresh Lantern index.

| Requests | Complete | Partial | Insufficient | Version unavailable | Operational errors | Citations replayed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Paired heading checks, 23 | 18 | 0 | 5 | 0 | 0 | 18/18 |
| Earlier heading checks, 21 | 15 | 0 | 6 | 0 | 0 | 15/15 |
| Earlier review and smoke cases, 128 | 68 | 16 | 41 | 3 | 0 | 84/84 |
| Total, 172 | 101 | 16 | 52 | 3 | 0 | 117/117 |

All 23 paired cases ran without generation. Every citation matched its Git commit, version, source bytes and lines. The verifier rejected 18 HTTPX and two demo citations presented for the wrong version. The 22 Lantern and HTTPX smoke responses matched the recorded JSON apart from the fingerprint. The four [score and margin limitations](lifecycle-review.md#offline-verification) remain.

The fresh Lantern index yielded three verified claims with zero grounding failures. Four deliberately malformed worker outputs produced the expected operational errors. Both explicit rationale controls answered directly and replayed.

The focused suite passed 298 tests and the full locked suite passed 527 on macOS arm64 with Python 3.12.16 and uv 0.13.13. Ruff lint, formatting, strict mypy and the isolated wheel checks passed. The source distribution, wheel and installed policy matched the fingerprint above. The [held-out review gate](evaluation.md) remains in effect.

## Annotated release status after `b1db3b3`

At `5fe9601` the opt-in MiniLM v3 policy used `lifecycle-v5` with fingerprint `ee0acf137c893732b37910d2d220b8de4b033159a044ca349d773a6d63a9eca4`. The score, overlap and margin floors were 2.0, 0.70 and 0.75.

I reproduced four incorrect removal claims on `b1db3b3`. All four citations replayed. The error was in deciding whether the quoted statement applied to version 2. The resolver now checks the visible status labels in the heading and its annotations before applying a version number. An unreleased section stays excluded through its descendants. The resolver evaluates siblings from their own heading paths.

To reproduce, use the [version 2 fixture and commands](#reproduce-the-ranking) below. For the standalone case, put only `## Unreleased (work in progress)` on line 1 and the removal sentence on line 3, separated by a blank line. For each mixed case, replace just the indicated heading in the original fixture. Rebuild the index separately for each case.

| Input | Answer at `b1db3b3` | Answer with `lifecycle-v5` |
| --- | --- | --- |
| Standalone planned removal | Removed, line 3 | Insufficient evidence |
| Line 5 becomes `### Unreleased (work in progress)` | Removed, line 7 | Deprecated and still usable, line 11 |
| Line 5 becomes `### Unreleased: breaking changes` | Removed, line 7 | Deprecated and still usable, line 11 |
| Line 3 becomes `## 2.0 (not yet released, subject to change)` | Removed, line 7 | Deprecated and still usable, line 11 |
| Original `### Pending requests` | Removed, line 7 | Removed, line 7 |

The [CLI tests](../tests/test_ask.py) also place a numbered child under an unreleased heading followed by a released sibling. Only the sibling supplies evidence. A conflicting removal under “Release TBD: breaking changes” prevents carrying the older statement forward. The [policy tests](../tests/test_polarity.py) cover inline Markdown, release annotations, ordinary feature names and the scope of nested headings.

### Offline development results

I used the existing BGE, MiniLM and SmolLM2 files with networking denied. The 21 heading checks include the four reproductions and controls for release dates, publication status, nested headings and siblings. None required generation. The counts exclude baseline runs, repeat checks, injected worker errors and the separate fresh Lantern index.

| Requests | Complete | Partial | Insufficient | Version unavailable | Operational errors | Citations replayed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Heading checks, 21 | 15 | 0 | 6 | 0 | 0 | 15/15 |
| Earlier review and smoke cases, 128 | 68 | 16 | 41 | 3 | 0 | 84/84 |
| Total, 149 | 83 | 16 | 47 | 3 | 0 | 99/99 |

Each replay matched the requested version, Git commit, byte range and lines. All 18 cross-version HTTPX attempts failed as expected. The 22 Lantern and HTTPX smoke responses matched the recorded JSON apart from the policy fingerprint. The four [score and margin limitations](lifecycle-review.md#offline-verification) remain. The separate fresh Lantern index yielded three verified claims with zero grounding failures. No held-out inference ran.

## Release context inheritance after `8288c93`

At `b1db3b3` the opt-in MiniLM v3 policy used `lifecycle-v4` with fingerprint `3d629fd033972ce9d6b8fd18d833a825b77f4be03f45582c06fff356b9f00c08`. The score, overlap and margin floors were 2.0, 0.70 and 0.75.

### Reproduce the ranking

Commit this `guide.md` in a local Git repository. Follow the [snapshot instructions](ask.md#use-your-own-snapshot) with package `demo`, version `2` and the v3 policy.

```markdown
# Changelog

## 2.0

### Pending requests

The deprecated `max_pending` option was removed.

## 1.0

The `max_pending` option is deprecated. It still works but will be removed later.
```

```sh
question='Is the deprecated `max_pending` option still usable?'
refbound --config ask.toml query demo "$question" --version 2 --diagnostic-candidates
refbound --config ask.toml ask demo "$question" --version 2 --json > answer.json
python -c 'import json, sys; print(json.dumps(json.load(sys.stdin)["citations"]["S1"]))' < answer.json |
  refbound --config ask.toml verify-citation demo --version 2 -
```

Before the change, “Pending requests” caused the resolver to exclude the removal as a planned change. It cited line 11 for version 2. The historical entry still ranks first at 8.6171. The removal ranks second at 6.4372. Both now compete, with a margin of 2.1798. The subsection inherits 2.0, so the latest applicable notice wins. The answer quotes line 7 directly. Version 1 retains the continued-use answer on line 11.

The controls cover a feature under a future release, a nested release overriding its parent, and planning headings including “Not yet released” and “Future releases”. An undated removal under “Release TBD”, a version marked “TBD” and a range spanning the pin each prevented a stale answer. The [CLI regression](../tests/test_ask.py) also checks a separate version 1 snapshot containing only the older notice.

### Offline verification

The development run used the existing local models with networking denied. Counts include repeated questions across policies and versions. They exclude the baseline, repeat runs, fault injection and a separate fresh index.

| Requests | Complete | Partial | Insufficient | Version unavailable | Operational errors | Citations replayed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Release inheritance, 14 | 11 | 0 | 3 | 0 | 0 | 11/11 |
| Earlier lifecycle, rationale and review probes, 92 | 45 | 14 | 32 | 1 | 0 | 59/59 |
| Lantern and HTTPX smoke, 22 | 12 | 2 | 6 | 2 | 0 | 14/14 |
| Total, 128 | 68 | 16 | 41 | 3 | 0 | 84/84 |

Every citation matched the requested binding, Git bytes and lines. All 18 attempts to replay HTTPX citations against the other version failed as expected. The 22 smoke responses matched the recorded JSON apart from the policy fingerprint. The four [score and margin limitations](lifecycle-review.md#offline-verification) remain. The new cases required no generator calls. The separate fresh Lantern index produced three verified claims with zero grounding failures. The [held-out review gate](evaluation.md) remains in effect.

The separate fault checks produced four expected `GENERATION_UNAVAILABLE` responses to invalid output. Both explicit rationale controls answered directly and their citations replayed. On macOS arm64 with Python 3.12.16 and uv 0.13.13, the focused suite passed 225 tests and the locked suite passed 454. Ruff lint, formatting, strict mypy and the isolated wheel checks passed.

## Positive evidence checks after `d298edd`

At `8288c93` the opt-in MiniLM v3 policy used `lifecycle-v3` with fingerprint `94fb9cc577e4645f1e295587f3bb93ca5c2199ed35fc8027abace0e964e9189e`. The score, overlap and margin floors were 2.0, 0.70 and 0.75. The index, model files, MiniLM v1 and v2 policies and M3 baseline were unchanged.

### Reproductions

The baseline CLI returned six complete answers and two generation errors across eight offline requests. All six citations verified. I used the same questions, sources and local models for the comparison. The two lifecycle cases used MiniLM v3. The three rationale requests ran under both v1 and v3.

* **Labeled exception.** In version 14, put “The deprecated `cache_dirs` option was removed.” on line 1 of `guide.md` and `- **Exception:** It is still available in compatibility mode.` on line 3. Ask “Is the deprecated `cache_dirs` option still available or was it removed?” The old answer omitted the exception. The corrected answer includes both sentences, and the citation preserves all three lines. Nested list items stay with their parent. A qualification with unclear scope prevents a definite answer.
* **Release context.** In version 16, put `## Not yet released` above the same removal and ask the same question. The old answer claimed removal. The new answer abstains. An undated changelog entry also cannot supply status. When a dated applicable entry exists beside it, that entry can still qualify. Conflicting release boundaries remain a veto.
* **Unrelated cause.** In version 20, use “The default request timeout is 30 seconds (logging is disabled because disk space is limited).” Ask “Why is the default request timeout 30 seconds?” alone and after “What is the default request timeout?” Both previously returned the full sentence as a complete answer. The first now abstains. The second returns the value alone, lists the rationale as unsupported and cites the unmodified sentence.
* **Explicit cause.** Use “The default request timeout is 30 seconds because longer waits block the worker.” Ask “What is the default request timeout? Explain why the default request timeout is 30 seconds.” The worker appended a period after the closing JSON brace. Both policies returned `INVALID_GENERATION`. Refbound now checks whether a single verified sentence independently answers the rationale and any paired value before calling the worker. Both return that sentence once with `generator: null`. The same check passes with the cause in parentheses. When the worker is needed, malformed output still fails the request.

The Markdown change uses the existing token stream. Context7 was unavailable. I checked `Token.level` in the locked markdown-it-py 4.3.0 source and inspected paragraph and list tokens. The outer list items had level 1 and the nested items had level 3. The decision uses the visible text only. Citation offsets still refer to the original Git blob.

### Verification

The deterministic [CLI tests](../tests/test_ask.py), [grounding tests](../tests/test_grounding.py) and [policy tests](../tests/test_polarity.py) cover these inputs, release ordering, ambiguous qualifications and the score and margin boundaries. The real-model checks used the local BGE embedder, MiniLM reranker and SmolLM2 generator with networking denied. The [Lantern walkthrough](../README.md#ask-a-question-and-replay-a-citation) and [HTTPX commands](httpx-ask-review.md#reproduction) describe the index setup. For each synthetic case above, commit the source in a temporary Git repository and follow the [snapshot instructions](ask.md#use-your-own-snapshot). Use `verify-citation` on each full citation and compare the byte and line ranges with the blob at its recorded commit.

The eight requests above now produce three complete answers, two partial answers and three abstentions. All five citations replay. These eight requests are included in the third row below. The counts describe requests, including repeated questions across configurations. They exclude the baseline, intermediate runs and a separate fresh-index check.

| Offline development requests | Complete | Partial | Insufficient | Version unavailable | Operational errors | Replayed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Prior lifecycle and version checks, 32 | 21 | 0 | 10 | 1 | 0 | 21/21 |
| Prior rationale checks, 30 | 8 | 10 | 12 | 0 | 0 | 18/18 |
| New review cases and controls, 22 | 12 | 2 | 8 | 0 | 0 | 14/14 |
| Lantern smoke, 5 | 2 | 1 | 1 | 1 | 0 | 3/3 |
| HTTPX matrix, 17 | 10 | 1 | 5 | 1 | 0 | 11/11 |
| Total, 106 | 53 | 14 | 36 | 3 | 0 | 67/67 |

The CLI verified all 67 citations. Their package, version, commit, byte offsets and lines matched the Git sources. All 18 HTTPX attempts to replay a citation against the other version failed as expected. The 22 smoke responses matched the recorded JSON apart from the policy fingerprint. The four [score and margin limitations](lifecycle-review.md#offline-verification) remain. These development checks do not establish general semantic accuracy. The [independent review gate](evaluation.md) still applies to the frozen held-out split.

On macOS arm64, with Python 3.12.16 and uv 0.13.13, the focused suite passed 204 tests and the locked suite passed 433. Ruff lint, formatting and strict mypy passed. The commands below still apply.

## Prior review at `d298edd`

The review of `d298edd` against `181e14f` used `lifecycle-v2` and fingerprint `6bb95e04a35ea5fd7f8ebacc5d5d1771f2c006c16dbb4529e9cc0b6d358dc619`. The score floor remains 2.0, minimum overlap 0.70 and margin floor 0.75. [Select the current policy file](ask.md#use-your-own-snapshot) with the same MiniLM reranker and index. A local copy of the older `lifecycle-v1` rules will fail the policy compatibility check. MiniLM v1 and v2 and the M3 policy files are unchanged.

### What changed

Before editing, I reproduced the three failures offline. All eight claims from twelve baseline requests passed citation replay. Replay checks the binding and bytes. Each of these failures involved interpretation of those bytes.

* **Exception.** The question asked whether the deprecated `cache_dirs` option was still available or removed. The passage had “The deprecated `cache_dirs` option was removed.” followed by “**It is still available in compatibility mode.**” A space and a newline caused abstention. A blank line produced an unconditional removal. The new decision uses the visible link labels, emphasis contents and inline code from CommonMark. It keeps adjacent paragraphs together and emits both sentences. The citation retains the original delimiters, line breaks and byte range. A condition without a clear subject can still cause abstention.
* **Release.** The same removal under “Breaking changes in 6.0” produced a current removal answer in snapshots 5 and 5.1. A bare “6.0” correctly prevented that answer. Both heading forms now use the same version comparison. Known future and unreleased entries are excluded before computing the score margin and ordering applicable notices. An unclear range or conflicting release headings prevent an answer.
* **Rationale.** Both MiniLM v1 and v3 previously marked “What is the default request timeout? Explain why the default request timeout is 30 seconds.” complete on Lantern 2. Its only relevant passage gives the value. A second fixture states “The default request timeout is 30 seconds, and logging is disabled because disk space is limited.” The logging explanation also incorrectly satisfied a timeout question beginning with “Why”. The answer check now looks for the requested proposition in the clause that the reason explains. Both fixtures support the value alone. “The default request timeout is 30 seconds because longer waits block the worker.” supports both parts in one claim.

The Markdown integration uses the existing locked markdown-it-py 4.3.0 parser. Context7 was unavailable in this session. I checked the installed `MarkdownIt.parse`, `parseInline` and `Token` definitions and inspected tokens for emphasized links, inline code, lists and paragraph breaks. No HTML rendering or link retrieval is required.

### Offline results

The CLI ran with networking denied on the development Mac. I used copies of the existing indexes for HTTPX and Lantern, temporary Git fixtures for the new passages and the provisioned embedding, MiniLM and SmolLM2 files. I checked every emitted citation with `verify-citation` and compared the package, version, commit, bytes and lines to Git.

| Development requests | Complete | Partial | Insufficient | Unavailable | Replayed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original review and controls, 16 | 9 | 1 | 5 | 1 | 10/10 |
| Follow-up reproductions, 12 | 4 | 3 | 5 | 0 | 7/7 |
| Lantern smoke, 5 | 2 | 1 | 1 | 1 | 3/3 |
| HTTPX matrix, 17 | 10 | 1 | 5 | 1 | 11/11 |
| Extra release and formatting checks, 10 | 8 | 0 | 2 | 0 | 8/8 |
| Extra rationale checks, 9 per policy | 4 | 4 | 10 | 0 | 8/8 |
| Total | 37 | 10 | 28 | 3 | 47/47 |

These are counts of requests across the named runs. Some questions occur in more than one run. The table excludes intermediate checks and repeats. There were no wrong-version citations, replay failures or operational errors in these runs. The separate fresh run of `probes/ask_smoke.py` also matched all five Lantern expectations and replayed three citations.

**Coverage changes against the twelve follow-up reproductions.** Two bold variants improved from abstention to a complete answer. The blank-line variant and “Compatibility mode still supports it.” now include the exception. Six previously complete answers lost unsupported coverage. The two future removals and the logging-only rationale now abstain. The combined logging fixture and both Lantern “explain why” runs return the value with the rationale marked unsupported. The two bare future headings continue to abstain.

No original review or smoke answer lost coverage. All 22 smoke responses matched the saved results apart from the policy fingerprint. The same four [score and margin limitations](lifecycle-review.md#offline-verification) remain. In the multipart `app` case, the removal also scored 1.81, below the 2.0 floor. The ordinary `proxies` question still uses the 0.26.0 continued-use notice for HTTPX 0.27.2 and the 0.28.0 removal for 0.28.1. Both the ordinary and either-or questions rejected cross-version replay.

The additional checks covered past, current, unreleased and ambiguous release headings, an emphasized link, the HTTPX `proxies` deprecation question and four phrasings against a mixed changelog. The latter had a future removal under “Breaking changes in 14.0” and continued use under “Changes in 13.0”. At version 13, two questions initially had margins of 0.727 and 0.078 because the future entry still competed with the current one. With the release filter applied first, all four returned the current notice at line 7. Diagnostic ranks still show the original scores. A tie between applicable entries still prevents acceptance.

The extra rationale runs included unanswered requests for reasons, mixed answers and an explicit explanation. The two policies returned identical text on the positive controls. The negative fixtures produced no rationale claims. These are development examples. The [independent review requirement](evaluation.md) still applies, and no held-out inference ran.

### Reproduction

The [CLI fixtures](../tests/test_ask.py) create temporary Git snapshots, build vectors with deterministic model substitutes and replay the resulting citations. The [grounding tests](../tests/test_grounding.py) cover ambiguous subjects, causal clauses and release headings. The [policy tests](../tests/test_polarity.py) check ordering, thresholds and opt-in selection.

On macOS arm64 with Python 3.12.16 and uv 0.13.13, all 146 focused checks and 375 full-suite tests passed. The full suite took 77.83 seconds. Ruff lint and formatting and strict mypy passed. The offline wheel and source distribution checks used isolated environments with hash-locked dependencies. The installed wheel passed `probes/m6_package.py`. The Linux x86-64 CI job was not run on this Mac.

```sh
uv sync --locked --python 3.12.16
uv lock --check
uv run --locked --offline pytest -q tests/test_grounding.py tests/test_polarity.py tests/test_ask.py tests/test_citation_integrity.py
uv run --locked --offline ruff check .
uv run --locked --offline ruff format --check .
uv run --locked --offline mypy --strict
uv run --locked --offline pytest
```

For a real-model run, use the [Lantern walkthrough](../README.md#ask-a-question-and-replay-a-citation) and the [HTTPX snapshots and replay commands](httpx-ask-review.md#reproduction). Use the [earlier review probes](lifecycle-review.md#reproductions-and-results) and the cases above. For a custom fixture, put the text in `guide.md`, commit it and [index the snapshot](ask.md#use-your-own-snapshot) with the stated version. For each claim, run `verify-citation` on the entire citation object at the requested version and compare the quote to the Git blob at the recorded byte and line offsets.
