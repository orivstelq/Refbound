# RB-MCP-2 | Prospective Cycle I protocol

This is an AI-authored engineering study. It is not independent adjudication or a reclassification of v2, M6, E1, E2, RB-MCP-1, answer accuracy or the Context7 comparison. The earlier evaluation motivated an ordinary local documentation control and explicit measurement of tool adoption. External model reviews cannot establish ground truth.

## Admission decision

**Closed before primary execution.** The eight-project pilot required 2 to 6 full repairs inclusive with ordinary documentation access. The first design and two revisions yielded 8, 8 and 7. Changes added production constraints and then interactions between operations, without changing the session time budget. The last revision was the stopping point. No primary cell started. This document freezes the intended comparison for audit. The manifest digest in this directory binds the private candidate, including its failed admission decision. Do not run it by overriding that decision.

Pilot revisions reuse projects and cannot be pooled as independent observations. The ten service checks on two pilot projects are separate from these headroom measurements. They do not qualify a ranking configuration. A future study needs a distinct, prospectively documented pilot with a realistic ordinary-search baseline, before any primary access.

## Units and interventions

One project is one paired unit. There are 48 new projects in four fixed groups of 12, in order: migration and compatibility, less familiar real library behavior, synthetic internal libraries, and workflows requiring multiple documents. None of the eight pilot projects or their revisions contributes to these results. The candidate includes 110 short integration notes across seven versioned packages, 96 visible tests and 154 hidden tests. The tasks, references and tests were written before any primary submission. Every starter must fail and every standalone reference must pass both original suites. Reference implementations and test expectations are separately written, without independent human authorship. Do not accept or modify primary labels on the basis of agent responses.

All arms have the same code, installed pinned dependencies and opportunity to inspect the runtime. Local manuals contain original reference notes and project conventions. They are fixture contracts rather than official vendor documentation. Only these manuals are indexed. The synthetic modules are local Python files versioned with their fixture.

| Arm | Intervention |
|---|---|
| A0 | No manuals or Refbound. The installed public libraries still expose source, signatures and docstrings. This measures withholding the additional documentation. |
| A1 | Same starter and local manual tree with ordinary filesystem search. Practical baseline. |
| A2 | A1 plus optional Refbound BM25 |
| A3 | A1 plus optional Refbound BGE hybrid |
| A4 | A1 plus optional Refbound BGE hybrid with MiniLM |
| A5 | A1 plus an explicit request to call Refbound before editing. Use hybrid, selected before the pilot for lower cost and broad top-five coverage in E1. |

The adapter hides the experimental legacy query and pins the effective mode in search_documentation. No synthetic tool responses. Inspect actual inventory, arguments, scores, representation and reranking fingerprints. Ordinary shell search remains available in A2 through A5. A0 is a descriptive information control and A5 changes the prompt. Neither comparison isolates a pure ranking effect.

## Execution and stopping

Use fresh ephemeral Codex 0.177.1 sessions with gpt-6.3-astra, low reasoning effort, default service, one attempt per cell, 180 seconds including startup. No API credentials, network-enabled project shell, unrelated tools, memories, previous outputs or hidden files. Use supported ChatGPT authentication only. The client itself needs service access. A native restricted filesystem policy permits the individual working directory and shared runtime reads. Agent logs remain private. External billing, background service internals and perfect containment cannot be independently audited.

Seed 126048 randomizes project pairs, arm labels and the order of six-wave blocks. Within a pair, two projects start three positions apart in a six-period balanced rotation. Every arm occupies each period twice per stratum. Each wave has two different projects and two different arms. In each stratum each task receives all arms once. Do not infer that host latency samples are independent. Check ChatGPT mode, service model, no available fallback credits, usage below 70% and free space above 44 decimal GB before each wave. Stop before another wave on failure or service interruption. No paid fallback or automatic model substitution. One full run only. Persist started cells, failed cells and unstarted positions separately. Never replay a completed cell.

## Scoring

Only solution.py is graded, isolated with the original fixtures. Run visible and hidden pytest tests separately with 22 seconds each. Full success requires successful session termination with usage record, unchanged other starter files and both complete suites green, with no skips. Partial means at least one passing test without full success. Count timeout, operational failure, malformed or missing submission, missing test output and test failure as non-success for started scored sessions. Do not include unstarted cells as failures. No inferential verdict until all 288 have been evaluated. Report any operational problems and the exact incomplete denominator. Retain raw failures and the original rubric.

Measure trace-based adoption, repeated identical arguments in one session, effective exact-version search, errors, missing replies, successful retrieval time, wall time, reported CLI tokens including cached context, child CPU and child high-water RSS where available. A shell command mentioning manual is a lower-bound proxy for ordinary inspection. Classify API error signals from test diagnostics separately from contract behavior. Report a secondary proxy requiring both suites to pass and the task's predeclared API names and keywords to occur as Python names, attributes, keyword arguments or literal words in the parsed submission. It can miss aliases and count unused code. It cannot substitute for semantic inspection or affect the repair outcome.

Replay every returned occurrence against the original Git object, byte offsets, digest, pin and database. Distinguish an incorrect request from wrong evidence for a requested pin. Complete evidence requires the bodies of all designated documents in successful search replies for the task. This is a strict coverage proxy over replies, not semantic entailment or proof that a user saw them. No search means no returned evidence. Count occurrences in search replies only. The coverage and byte replay denominators exclude non-search tool responses. Do not give credit for an unobserved citation.

## Analysis fixed before primary execution

Compute paired success differences including all operational failures. Tabulate wins, regressions, ties, arm totals and stratum results. Use the exact two-sided binomial McNemar test on discordant tasks. For B minus A count B-only successes as gains, A-only successes as losses. Compute descriptive percentile 95% intervals using 20,000 paired task bootstrap draws within strata, seed 20261231. No extrapolation from all-tie resamples. Holm-adjust a single family of six comparisons at 0.05: A2, A3, A4 and A5 versus A1, plus A3 versus A2 and A4 versus A3. A1 versus A0 is descriptive. No selective replication or power claim.

A positive practice claim requires at least ten percentage points of gain, at most four task regressions, adjusted p at most .05, lower interval above zero, at least 24 exact-target searches by distinct intervention sessions, returned verified evidence, zero wrong or unverifiable citations and no missing replies in the pair. Also require a complete protocol and no material operational confound. An A5 result applies only to requested use. Ranking superiority cannot be inferred from API access, passage coverage or uncontrolled query choice.
