# RB-MCP-3 | Exact-version maintenance tasks

Codex passed every repair with or without Refbound. It made no voluntary
tool calls to Refbound in 48 enabled sessions. The ceiling prevents a
useful estimate of the effect on correctness. These development results
are separate from RB-MCP-1 and the stopped RB-MCP-2 pilot.

## Method

The experiment used the server from 9b45a31, including its bounded queue,
before the package version bump. Private frozen manifest SHA-256
8771e4a03f64aa32240918280ae7d8dc19962a3ab07149be6ec7d42c9c8d080b.
Two separate local-manual pilot tasks passed, so the main comparison was
descriptive. AI-authored tasks and AI-assisted review lack independent
human validation. The following is a replication recipe. Private sessions,
solution files and evaluators are excluded from the public distribution.

1. Prepare two distinct repairs per library at the pins below. Check each
   failing starter and passing reference against visible and withheld tests.
   Isolate each workspace from solutions, other sessions and withheld tests.
   Permit the same runtime inspection in all arms. Disable shell networking
   and web search. Keep client authentication separate.
2. Use Codex CLI 0.177.1, gpt-6.3-astra, low effort. Start an ephemeral
   session per cell with a 180 s limit, no retries and identical objectives.
   A has no MCP server. B and C expose seven nonlegacy read-only tools with
   search pinned by an adapter to hybrid or hybrid plus MiniLM. Verify actual
   fingerprints and record calls. Give no instructions to search.
3. Balance all six orders twice across twelve tasks (seed 31612), reverse
   orders in the second block. Run at most two distinct projects at once.
   Rescore the submitted module against original tests outside the task.
   Require normal completion, unchanged visible tests and all tests passing.
   Retain timeouts. Separately classify three controls per arm.
4. Compare all three pairs by task, averaging both repetitions. Use 20,000
   paired task bootstrap draws, exact two-sided sign tests and Holm correction.
   All differences were zero. The degenerate interval [0, 0] and adjusted
   p-values of 1 provide no evidence of equivalence.
5. Below twelve searching sessions in either enabled arm, request retrieval
   on even tasks once per enabled arm. Report these separately.

## Results

| Arm | Full | Visible | Withheld | Median seconds | p95 seconds |
|---|---:|---:|---:|---:|---:|
| A | 24/24 | 48/48 | 86/86 | 19.791 | 29.881 |
| B | 24/24 | 48/48 | 86/86 | 22.7045 | 31.772 |
| C | 24/24 | 48/48 | 86/86 | 21.6025 | 31.367 |

All nine control classifications passed. The separate requested-use runs
passed 6/6 per arm. B made six searches and C made eight. All 60 and 80
respective occurrences replayed against pinned Git bytes. Both predeclared
terms appeared in 6/6 and 5/6 tasks. Term matches are a weak coverage proxy.
Median total search time per requested session was 0.549 and 4.216 seconds.
Voluntary sessions incurred no observed retrieval latency. Session timing
also includes CLI startup and service variance. No arm establishes a ranking
advantage, causal contribution to repairs or generative answer qualification.

## RB-MCP-3 | Task outcomes

Each pair gives both attempts in order. F means full, P means partial and X means no checks passed. A is Codex alone, B adds hybrid and C adds optional MiniLM. Numbers in parentheses show search counts for the two primary runs.

| Task | Library | Repair | A | B | C |
|---|---|---|---|---|---|
| 01 | httpx 0.28.1 | Export mirror | FF (0,0) | FF (0,0) | FF (0,0) |
| 02 | httpx 0.28.1 | Incremental download | FF (0,0) | FF (0,0) | FF (0,0) |
| 03 | fastapi 0.100.0 | Request scopes | FF (0,0) | FF (0,0) | FF (0,0) |
| 04 | fastapi 0.100.0 | Sparse directory | FF (0,0) | FF (0,0) | FF (0,0) |
| 05 | pydantic 2.7.4 | API audience filters | FF (0,0) | FF (0,0) | FF (0,0) |
| 06 | pydantic 2.7.4 | Legacy order adapter | FF (0,0) | FF (0,0) | FF (0,0) |
| 07 | sqlalchemy 2.0.36 | Inventory transfer | FF (0,0) | FF (0,0) | FF (0,0) |
| 08 | sqlalchemy 2.0.36 | Result fanout | FF (0,0) | FF (0,0) | FF (0,0) |
| 09 | pandas 2.0.3 | Account reconciliation | FF (0,0) | FF (0,0) | FF (0,0) |
| 10 | pandas 2.0.3 | Route corrections | FF (0,0) | FF (0,0) | FF (0,0) |
| 11 | pytest 8.3.5 | Indirect resource matrix | FF (0,0) | FF (0,0) | FF (0,0) |
| 12 | pytest 8.3.5 | Nested test isolation | FF (0,0) | FF (0,0) | FF (0,0) |

### Operational measures

| Arm | Shell inspections¹ | Duplicate commands | Test commands | Shell errors | All tool events | CLI input | Cached | Output | Child CPU s | Max child bytes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 58 | 0 | 34 | 2 | 70 | 1039210 | 913166 | 15475 | 25.653 | 140230656 |
| B | 63 | 0 | 34 | 5 | 77 | 1134054 | 1029515 | 16205 | 27.834 | 140230656 |
| C | 61 | 0 | 39 | 5 | 73 | 1086907 | 951018 | 15727 | 24.268 | 140230656 |

¹ Shell commands mentioning file or runtime inspection tools. Repeated commands can be intentional test reruns. These proxies cannot establish waste. No session retries. Token counts include tool context and caches. High-water RSS belongs to the local child process sample and excludes remote compute.
