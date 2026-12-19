# Historical lexical retrieval

Use `query --mode bm25-scoped` to rank Markdown in the requested snapshot using term frequencies and document-length statistics from that snapshot. This is a retrieval-only mode. It returns ranked, source-verified citations with sufficiency `not_assessed`. It uses the existing index format and works offline without an embedding model.

The original `bm25` mode filters to the requested snapshot before returning results, but its FTS5 ranking statistics include other indexed versions. Adding other versions can therefore change the order of an existing version's citations. The hybrid path continues to use the original BM25 channel. The scoped mode builds a query-local FTS5 table in memory from the chosen snapshot. This preserves historical rankings across unrelated ingestions at the cost of reading the selected snapshot for each lexical query.

The mode accepts up to 4,096 occurrences and 4 MiB in total UTF-8 retrieval text, heading text and paths. It checks the three-second work budget during table construction and matching. An oversized query returns `RETRIEVAL_UNAVAILABLE` with diagnostic `SCOPED_BM25_BUDGET_EXCEEDED`. The operator can explicitly select the original indexed BM25 mode for larger snapshots.

## Reproduce the development cases

From a source checkout with the locked Python 3.12 environment, run the probe against a new directory. It creates its own Git repository, two immutable commits and a SQLite database. It requires no remote repository, model downloads, or evaluation data files.

```sh
work=$(mktemp -d)
uv run --locked --offline python probes/upgrade_development.py "$work/probe" --repetitions 15
uv run --locked --offline refbound --db "$work/probe/index.sqlite" \
  query lantern-folio 'cinnabar handoff' --version 1.0 --mode bm25-scoped
```

The synthetic package has 16 Markdown files in v1.0 and 89 in v2.0. The public probe defines seven answerable cases using literal source markers, plus five controls covering unavailable scope, absent vocabulary, an unavailable API name, an untrusted passage and conflicting statements. It checks the commit, source path, UTF-8 byte span, line range and digest of each returned citation against the original fixture bytes, including a CRLF document and a shared passage under two paths. It also verifies that a previously issued v1.0 citation still resolves after ingesting v2.0.

| Retrieval mode | Relevant at rank 1 | Relevant in top 3 | Mean reciprocal rank at 3 |
| --- | ---: | ---: | ---: |
| Original BM25 | 5/7 | 6/7 | 0.786 |
| Snapshot-local BM25 | 6/7 | 7/7 | 0.929 |
| Hybrid with deterministic test vectors | 4/7 | 6/7 | 0.714 |

These measurements come from the two synthetic commits named in `results.json`. Before rival ingestion, both lexical modes placed the correct v1.0 K19 routing citation first. After 72 paint-catalog pages made the word “cinnabar” common in the combined index, the original BM25 mode returned three v1.0 handoff-desk passages. Snapshot-local BM25 returned the same three citation IDs in the same order as before. The rename case remained at rank two.

The hybrid run uses the production partitioned vector lookup, BM25, symbol lookup and reciprocal rank fusion with a declared test representation. A normalized 64-dimensional hashed word count supplies the vectors. These results measure that pipeline under this substitute. They do not measure embedding-model or reranker quality. The probe runs no calibrated sufficiency policy or held-out inference. Its `--baseline` option exercises only the two v0.1-compatible retrieval paths.

The lexical modes returned no matches for an absent word and no citations for a missing version. Wording about a missing API still matched related words within the correct snapshot. Two contradictory season-latch passages both appeared for review, with the result explicitly marked unassessed. A real source warning accompanied the mint-marker passage containing a hidden HTML comment. These cases distinguish the validity of a citation from whether its text answers the question.
