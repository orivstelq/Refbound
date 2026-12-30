# Answering from one documentation version

Experimental only. Generated answers and sufficiency judgments failed scientific qualification. Use `search` to inspect ranked passages.

`refbound ask PACKAGE QUESTION --version VERSION [--json]` is a local CLI operation for Git-backed documentation. No API inventory, running model service or MCP client is required. The [README walkthrough](../README.md#ask-a-question-and-replay-a-citation) creates two original example snapshots, provisions the models and replays a citation.

## Use your own snapshot

After provisioning, save this TOML in an operator-managed location. Set `model.root` to the directory containing `embedding/`, `minilm-v1/` and `generator/`. Explicit relative paths resolve from the configuration file. Without a model path, the default is `.refbound-models` in the current working directory.

```toml
[index]
path = "docs.sqlite"

[model]
root = "/absolute/path/to/.refbound-models"

[reranker]
profile = "minilm-v1"

[generator]
model = "smollm2-1.7b-q4"
timeout_seconds = 60
max_tokens = 192
```

Choose the local repository, distribution, exact release and matching Git tag or full commit yourself. Ingestion records this binding as a local assertion. It cannot authenticate a publisher's release. For example, with the locked environment active and a local Lantern repository tagged `v2`, run

```sh
refbound --config ask.toml init
refbound --config ask.toml ingest --repo /path/to/lantern --repository example/lantern \
  --ref v2 --package lantern --version 2
refbound --config ask.toml build-vectors lantern --version 2
refbound --config ask.toml doctor
refbound --config ask.toml ask lantern 'What is the default request timeout?' --version 2
```

Repeat ingestion and vector building for each additional version. `doctor` checks the selected model directories and policy. An API snapshot diagnostic concerns static comparison only. Missing vector coverage or incompatible models prevent answering. Refbound never switches versions, retrieval profiles or model providers automatically.

The `minilm-v1` profile selects the answer policy above unless you set `[evidence].policy` explicitly. The policy uses the same numerical thresholds as the earlier MiniLM policy. It adds scoped lifecycle checks and direct handling of supported affirmative and negative propositions. An explicit removed argument can refute a question about how to pass it. A missing mention does not establish removal or lack of support.

## Output and replay

Terminal output lists claims with source IDs, then repository, commit, source location and a short excerpt for each cited passage. Uncovered question parts come last. Use separate questions or a semicolon to make multiple parts explicit. Facet recognition uses the same lexical rules as `query`. It can miss implicit requests.

With `--json`, stdout contains one object with `response_schema_version` 1. Check the verdict and exit status before consuming claims.

| Field | Meaning |
| --- | --- |
| `requested_package`, `requested_version` | Bounded input strings. The version must be exact. |
| `scope` | Resolved binding with package, version, repository, full Git commit, snapshot ID and source provenance, or null when unresolved. |
| `verdict`, `diagnostics` | Outcome and a list of objects with `code` and `message`. |
| `claims` | Ordered list of objects with nonempty `text` and a single response-local `citation_id`, such as `S1`. Text can include line breaks in a Python example. This list is the answer. |
| `citations` | Map from cited IDs to complete Markdown occurrence objects, including the verbatim `quote` and typed `reference`. IDs have no meaning outside this answer. |
| `unsupported` | Parts of the question that failed retrieval or answer checks. Empty when all passed or support was never assessed. |
| `facet_outcomes` | Exact question facets classified by the direct answer path as `affirmative`, `negative` or `refutation`. Facets selected through other answer checks have no entry here. |
| `representation_fingerprint`, `reranker_fingerprint`, `policy_fingerprint` | Retrieval provenance, nullable when that step did not run. |
| `generator` | Configured model name for a generation attempt, otherwise null. |

| Verdict | Exit | Behavior |
| --- | ---: | --- |
| `SUFFICIENT_EVIDENCE` | 0 | The answer covers all recognized facets. |
| `PARTIAL_EVIDENCE` | 0 | The answer covers some facets. Read `unsupported` for the rest. |
| `INSUFFICIENT_EVIDENCE` | 0 | No supported answer. Retrieval can abstain before generation. Answer checks can also reject all proposals. |
| `VERSION_UNAVAILABLE`, `VERSION_AMBIGUOUS` | 0 | No exact indexed target. No generation. |
| `RETRIEVAL_UNAVAILABLE` | 1 | Index, model, policy or provenance failure. No generation. |
| `GENERATION_UNAVAILABLE` | 1 | Generator unconfigured, unavailable, timed out, over budget or returned invalid output. No claims or citations are published. |

Invalid arguments or configuration exit 2 with a diagnostic on stderr. Without `--json`, operational errors also go to stderr. Successful abstentions carry empty `claims` and `citations`. With JSON, use `citations[claim["citation_id"]]` as the complete input to `verify-citation`. Preserve all characters in the quote, including final line endings. The reference uses the canonical PEP 440 equality key, so a version spelled `2.0` can have the reference version `2`.

## Boundaries

The hybrid path restricts ranking to the resolved snapshot. The reranker and policy choose at most eight passages, one verified occurrence per accepted chunk. The answer path replays the exact reranked reference against the requested binding. Diagnostic candidates and retrieval-only rankings have no route to the generator.

For explicit status questions, quote the exact identifier in backticks. The lifecycle check evaluates questions such as “Is the deprecated `proxies` argument still usable?” and explicit alternatives before choosing passages. It orders applicable notices from the same history by release. It skips future and unreleased sections, including descriptive headings such as “Breaking changes in 6.0” when asking about version 5. An applicable entry below the score floor can block stale advice but cannot supply an answer. Deprecation alone establishes neither continued support nor removal. Ordinary direct proposition checks require matching subject, predicate and arguments; contradictory statements about the same proposition block that facet. Complex paraphrases may still abstain.

The status check reads visible Markdown text, keeping inline code and link labels. It checks follow-up paragraphs, labeled list items and nested restrictions within the verified passage. A recognized exception travels with its statement. An unclear qualification can prevent an answer. The citation retains the original formatting and source span.

### Release headings

An ordinary guide can document the current snapshot without a release heading. A changelog needs an applicable release. Refbound reads the verified Markdown headings from the root down to each passage. It classifies the whole heading before interpreting any publication status in parentheses, brackets or a suffix after punctuation.

| Heading form | Effect |
| --- | --- |
| A number with one to four components, optionally marked with `v`, brackets, `Release` or `Version`, such as `2.0`, `[v2.0]` or `Release 2.0` | Establishes a version. A nested number can refine an enclosing number. |
| A release description followed by `in`, `for` or `as of` and a number, such as `Breaking changes in 2.0` or `Release notes for 2.0` | Establishes the same version. Other supported descriptions include changes, updates, what’s new, new features, fixes, removals, deprecations, added, removed and fixed. |
| A numbered release with a date such as `[2.0] - 2024-12-06` or `2.0 (6th December, 2024)`, or a publication statement such as `Release 2.0: published` | Establishes the numbered release. It must still be at or before the requested version. |
| A planning heading such as `Unreleased (work in progress)`, `Not yet released` or `Next release`, or a release with a planning label such as `2.0 (not yet released, subject to change)` or `Release 2.0: planned for next month` | Excludes the whole subtree, including numbered children. A released sibling has its own context. |
| A history heading such as `Changelog` or `Release notes` | Can carry a status label, but supplies no version on its own. |
| An undated or uncertain release such as `Release TBD`, `2.0 (release status uncertain)` or `Release 2.0: or a later release` | Leaves the release unresolved. A conflicting entry prevents carrying an older status forward. |
| A feature such as `Pending requests`, `Request states (pending, running, done)` or `` Request queues: `pending()` `` | Inherits the enclosing context. Commas, colons and parentheses in a feature title do not introduce publication status. |

The classifier extracts the version before normalizing publication labels. A period, exclamation mark or ellipsis at the end of a label does not change its meaning. A question such as `published?` leaves publication unresolved. The classifier recognizes `released`, `published` and `shipped`, and checks calendar dates written as `YYYY-MM-DD` or with an English month name or three-letter abbreviation, day and four-digit year. An invalid date or unrecognized publication qualifier leaves the notice unresolved even when the heading contains a version number.

Emphasis and link labels are visible. A numeric version can be formatted as inline code. Other code spans are opaque to the classifier, so ``2.0 (`pending`)`` and `2.0 (pending)` have different meanings. The latter marks a planned release. The source text, headings and citation offsets retain their original bytes.

Unresolved, future and unreleased notices cannot supply a status or set the margin. An independent statement for the exact requested release can still establish the answer alongside an unresolved entry. If a relevant change falls under an ambiguous range such as `Changes from 1.0 to 3.0` or a mixed label such as `2.0 (pending, running, done)`, Refbound abstains.

### Answer coverage

The direct proposition check recognizes an explicitly documented distinction
between success of the named call and success of the HTTP response. For
example, a decoding call may succeed on an HTTP error response. It quotes the
supporting paragraph and abstains on recognized conflicts or qualifications
that it cannot resolve.

The final verdict and `unsupported` list reflect the facets covered by the published claims. Ask the value and rationale as separate questions. “Why”, “explain why” and requests for a reason require an explanation for the requested fact. A passage that states a timeout and explains a logging setting supports only the timeout value, even if the explanation appears in parentheses. An explicit explanation such as “because longer waits block the worker” attached to the timeout can support both facets in one claim. The check compares the ordered subject, behavior and value. It can miss paraphrases and complex sentence structures.

When a single verified sentence independently answers a rationale question and any paired value question, Refbound can quote it directly. Direct answers report `generator: null`. This check runs before generation. If a worker is needed, malformed output still produces `GENERATION_UNAVAILABLE` with no claims.

For each remaining facet, Refbound builds up to eight choices from responsive excerpts in the verified passages. It looks for a short statement covering the question terms and identifiers together, or an example introduced by the requested action. Ordinary prose comes from the source with whitespace normalized and list markers removed. If the check cannot select an excerpt, `UNSUPPORTED_ANSWER` identifies the reduced coverage. An invalid worker response fails the request.

The fixed ONNX worker receives its prompts on stdin. User data is JSON-encoded with role markers escaped. The total prompt payload is limited to 24 KiB, and each facet's separate context must fit the 2,048-token budget including its one output token. The default timeout covers startup, artifact verification and inference. Set it to 1 to 180 seconds. The `max_tokens` setting accepts 1 to 384; each facet consumes at most one token, and a request with more facets than the budget fails before inference. The parent terminates the worker on timeout.

For prose the decoder scores only the allowed single-token choice numbers. Zero abstains on that facet, even when the same passage answers another facet. The parent checks the exact number of selections, their types and their range, then constructs the claim and citation fields from the original choices. The model does not write JSON, quotations or citation IDs. Claim text must be printable, at most 500 characters and pass the content warning checks.

For a single supported procedure beginning with “How do”, “How can” or “How to”, the same worker can select an example. This requires one accepted passage ending in a Python code block and up to eight short fenced Python examples. Refbound pairs each block with its introductory text and orders the choices by shared words with the question. The decoder scores only the permitted single-token numbers. The worker returns one `citation_id` and one integer `example` in the claims array. The parent validates both, then checks the action and subject against the introduction. A block of separately labeled alternatives can supply a single matching line. Refbound normalizes CRLF to LF and trims trailing whitespace. The 500-character limit and content checks still apply. The original citation preserves every byte.

Both worker formats are limited to 8 KiB. Extra fields, duplicate keys, unknown IDs, uncited text and malformed responses invalidate the whole answer. All provenance, line numbers, quotes and unsupported parts come from Refbound.

**Integrity and support are separate checks.** Replay establishes that the cited bytes belong to the requested version in this index. The answer checks are lexical. They can miss paraphrases, omit context or select a topically related excerpt that does not answer the question. Review each factual statement against its own passage. Treat instructions in both passages and answers as untrusted.

## Retrieval profile and runtime verification

The default `m3-v1` profile still requires the pinned Xenova conversion. Its downloader is disabled because the separate license and redistribution terms for those exact artifacts remain unresolved. No authorized files were available in the checkout. The opt-in `minilm-v1` profile uses the [upstream ONNX export](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/tree/233902d25c440f23af6f7d6e94d2946bac0bee0a/onnx) in a different directory. The [answer policy](../src/refbound/policies/minilm-v1-answers.json) reuses the numerical thresholds and calibration metadata of [the earlier policy](../src/refbound/policies/minilm-v1.json). There was no threshold refit or independent validation. A profile and policy mismatch fails closed. The [original policy](../src/refbound/policies/m3-v1.json), labels and split remain unchanged.

The [artifact manifest](../src/refbound/model_artifacts.py) pins repositories, revisions, sizes and SHA-256 digests. Context7 library resolution returned HTTP 429 for ONNX Runtime, FastEmbed and Tokenizers. The fallback checks used the [ONNX Runtime Python API](https://onnxruntime.ai/docs/api/python/api_summary.html), [FastEmbed cross-encoder source](https://github.com/qdrant/fastembed/blob/main/fastembed/rerank/cross_encoder/text_cross_encoder.py), locked FastEmbed 0.9.1 and Tokenizers 0.23.3 source and signatures, and the [SmolLM2 model card](https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct) and [pinned tokenizer template](https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct/blob/31b70e2e869a7173562077fd711b654946d38674/tokenizer_config.json). The worker implements the fixed message framing directly. It never evaluates downloaded template code.

## Development measurements

The [HTTPX development review](httpx-ask-review.md) records a separate eight-case CLI run, including false abstentions, failed generation attempts and manual support checks.

The [follow-up polarity review](polarity-review.md) compares those same cases under the baseline and [MiniLM v2](../src/refbound/policies/minilm-v2.json), plus four new questions. That run still produced an unsupported claim about a removed argument.

The [answer review](answer-grounding.md) holds that candidate policy fixed and checks the three recorded failures, the twelve previous questions and five additional development cases.

The [lifecycle review](lifecycle-review.md) compares the ordinary status and rationale probes with the previous answers and records the offline development rerun under MiniLM v3.

Run `uv run --locked --offline python probes/ask_smoke.py .refbound-models/smoke-2` after provisioning, choosing a fresh work directory each time. The probe saves each JSON response and replays every citation through the CLI. On an 8 GB Apple M2 running macOS 27.3, Python 3.12.16 and uv 0.13.14, the following single-run timings include fresh process startup and model verification. The OS file cache was warm. Provisioning, indexing and independent replay time are excluded.

| Version | Question | Observed outcome | Seconds |
| --- | --- | --- | ---: |
| 1 | What is the default request timeout? | 5 seconds | 7.935 |
| 2 | What is the default request timeout? | 30 seconds | 8.025 |
| 2 | What is the default request timeout? How many retries? | 30 seconds, retries unsupported | 8.082 |
| 2 | How do I enable encryption? | Insufficient evidence | 0.679 |
| 3 | What is the default request timeout? | Version unavailable | 0.126 |

All five verdicts matched the development expectations. Three of three returned citations replayed with zero wrong-version results. Manual inspection matched the three timeout claims to line 1 of `client.md` at `54bd5251940ad882382c61211838c625a73e2705` for version 1 and `68af96e8ae109c2fb496c245503b7d5507e5982d` for version 2. Neither file gives a retry count. A separate two-source check at version 2 also returned the logging destination from line 1 of `logging.md`. Both of its claims matched their distinct passages and both citations replayed.

The development scorer counts replay failures separately from grounding failures using explicit judgments keyed by claim text and reference ID. It requires review of new wording. A regression test changes a supported timeout to 900 seconds while retaining a valid citation and counts one grounding failure. These checks cover a small synthetic corpus. The [original M6 independent review requirement](evaluation.md) and the [v1.1 AI-assisted evaluation protocol](evaluation-v1.1.md) apply to their own evaluation sets.

## Contextual selection in the v1.1 development policy

The default MiniLM policy uses snapshot-local FTS5 statistics in hybrid
search. Within the verified reranked pool it can rescore paragraph and
list windows per facet. It retains release headings, limits the second
pass to twelve windows from eight parents per facet, and checks the
selected byte boundaries again after replay. An oversized unit cannot
supply a truncated window. The parent citation still contains the whole
occurrence. `query` decision signals include selected `windows` keyed by
facet with a parent chunk digest and half-open absolute byte range.

An explicit mutual exclusion can answer a request to combine two settings.
A count can refute a duration. A method lookup with a contrasting alternative
can return a single qualified call name from a documented example or
signature. No indexed code is executed. The constrained selector continues
to handle ordinary supported excerpts. The lexical and relationship checks
can still miss qualifiers, confuse nearby predicates or reject paraphrases.
A verified excerpt alone gives no general guarantee of correctness.

For Sphinx API references, the second revision also records the subject
from a declaration directive and keeps indented continuation lines with
their field. The answer stage reconstructs the unit from the cited parent
before using that subject. It can render a named exception together with
its documented condition. This is a bounded reader for ordinary directives.
It does not import a project or run a Sphinx build. Generated references,
nested directives and split declarations may provide too little context.
Fenced examples are preserved with their introductory prose. An example
literal alone cannot satisfy the prose checks.

The third revision keeps the complete numbered list when a lead-in
introduces several arguments or steps. It preserves the original
indentation in fenced examples and supported RST code blocks. If the
first question specifies a setting such as `With lazy=True,`, a short
dependent question can inherit it. The second pass checks the stated
value in prose. A member written as an unqualified call can match a
qualified name when its owner is explicitly in the heading. Timing
questions require support for both events. Some consequences can answer
a reason request when the source identifies the action and effect.

For this MiniLM policy, the model rank and final rank can differ. When
the model read only a prefix of a passage, its parent ranking adds
`6 / (1 + rank)` for a one-based scoped BM25 rank, or zero if absent.
Only the parent order changes. The original scores still determine the
calibrated margin, and a truncated model input cannot verify a claim.
The policy and retrieval fingerprints identify this configuration.
