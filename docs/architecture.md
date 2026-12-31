# Architecture

See the [1.2 workspace guide](workspace.md) for managed pins, short commands and model-free MCP setup. The explicit index interfaces below remain available.

Refbound stores local evidence for immutable versions of Python distributions. It uses a single SQLite store and a stdio boundary for external clients.

1. **Ingest.** Select a local Git repository and ref or a curated release with a pinned commit and documentation selection. Read and verify immutable commit, tree and blob data through isolated Git commands. Parse UTF-8 Markdown, or scoped RST and MDX source, and atomically publish the version binding, snapshot occurrences and FTS rows. Identical chunks can share content storage without sharing version membership.
2. **Build vectors.** Verify explicitly provisioned model files. Compute reusable CPU embeddings from original chunk content. Activate a complete representation-specific sqlite-vec partition in one transaction.
3. **Query.** Resolve the exact version. Limit lexical, symbol and dense candidates to its snapshot. Fuse ranks deterministically, rerank a bounded set locally, then apply the configured development-calibrated evidence policy. Validate each span against the original bytes before returning it.
4. **Compare APIs.** Build a separate static Python inventory from verified Git blobs with locked Griffe. Disable code imports and dynamic inspection. Compare two exact endpoints and distinguish unresolved or incomplete inventories from established additions and removals.
5. **Verify.** Read immutable scope and source bytes through typed Markdown and API references. Cross-version references fail even when the text or commit is identical.
6. **Serve.** The CLI and eight MCP tools use shared local operations. The MCP process opens the operator's database read-only, with one worker for inference and one for other reads. Each allows up to two waiting documentation searches. Model sessions initialize lazily. Native work may outlive a deadline until its current batch returns.
7. **Answer.** The CLI replays accepted Markdown citations, sends only supported facets and labeled quotes to a local ONNX worker, then checks the returned claims and resolves the source IDs. [Answer contract](ask.md)

The database supports schemas 1 and 2. Queries keep Markdown and API storage logically separate. The MCP wire protocol, application payload schemas, SQLite schema and package version are independently versioned. [Specification](../SPEC.md), [Security requirements](../SECURITY.md)


```mermaid
flowchart LR
  Git[Committed docs and code] --> DB[Versioned SQLite snapshots]
  DB --> Retrieval[Lexical, vector and symbol retrieval]
  DB --> API[Static API inventory]
  API --> Gate[Two-version call binding]
  Caller[Caller AST] --> Gate
  Gate --> Report[Cited CLI or MCP finding]
  Retrieval --> Evidence[Verified source spans]
  Evidence --> Policy[Accepted passages]
  Policy --> Generator[Local generation]
  Generator --> Answer[Claims with verified citations]
```

The caller check shares one read transaction across exact version bindings, API inventories and individual declaration lookups. It deduplicates verified declarations by dotted symbol and uses argument counts and names as inputs. The separate opt-in snapshot lexical search reads exact-snapshot rows and builds a bounded scratch FTS table. The database schema remains at version 2 and older Markdown-only indexes can still be opened.

The browser demo performs lexical ranking over a bundled HTTPX and Flask corpus exported by the [corpus probe](../probes/site_corpus.py). Upgrade examples are CLI recordings with verified citations, exported by the [recording probe](../probes/site_demo.py). The site has no access to the local index, model runtime, MCP server, or private evaluation artifacts.

The v1.1 MiniLM hybrid path builds its lexical ranks from a bounded
snapshot-specific FTS table. The original BM25 reporting mode retains
its documented corpus-wide statistics. A second bounded ranking pass
can select contextual source windows for individual facets. Selection
points back to a verified parent and exact source bytes. The CLI repeats
the boundary and responsiveness checks after citation replay.

## Managed workspace in 1.2

The terminal layer shares action handlers with short commands. Project detection reuses the static dependency parser. The workspace writer serializes managed changes under an advisory lock, stages a SQLite backup, validates a pinned Git snapshot and its license file, then imports documents and supported declarations. Batched Git tree reads check frame order, byte budgets and each object digest independently. The original strict blob checks remain in place. SQLite backup commits validated changes to the live database. The active pin is updated separately by atomic rename and checked again on use. A failed selection can be recovered with use. Readers replay bytes from the stored snapshot. A cached add selects the existing pin. Incremental additions retain existing data, with a full database copy for isolation. Rebuild invalidates only that pin's optional vectors. Concurrent unmanaged writers against this database are unsupported.

## Direct text inference in 1.3

The graph adapter verifies all pinned model files before opening local CPU sessions. BGE and MiniLM use int64 token IDs, masks and type IDs with right truncation to 512 tokens and dynamic batch padding. BGE uses float32 CLS vectors and L2 normalization. The existing normalization and query prefix remain in the embedding layer. MiniLM uses longest-first pair truncation and one scalar logit per pair. Separate unpadded tokenizers preserve the previous length diagnostics. Shape, dtype and finite-value checks precede ranking. The adapter never fetches models.

The historical FastEmbed version in representation and calibration hashes identifies the original byte contract. It is not a runtime import. Reuse a matching index only with the original digest, tokenizer, preprocessing and representation. Never relabel other vector rows. New reranked searches use minilm-v1. Legacy calibrated requests retain m3-v1 and require the exact separately entitled Xenova conversion. The [local comparison](development-1.3.md#model-compatibility) covers the exact legacy files on Apple silicon. There is no automatic fallback between profiles.

An optional fixed project directory extends MCP search with dependency metadata. Scope resolution precedes ranking. The server checks the curated commit and repository against the actual result before sending any implicitly pinned evidence. Compound searches share a queue slot and deadline. Each subquery can contribute a complete source passage. Focused scoring and rule generation remain separate research paths.
