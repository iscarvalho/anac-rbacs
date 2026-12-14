# ANAC RBAC search for AI agents

An MCP server that lets AI agents search Brazilian civil aviation regulations (the RBACs published by ANAC) and answer with citations down to the paragraph, such as `RBAC 121.135(a)(2)`. Connect it to Claude Desktop, Cursor or VS Code, ask a question in Portuguese, and the agent finds the provisions that answer it, reads them in full and tells you exactly where each statement comes from.

This repository is also a case study. Most of the work went into the questions every retrieval project runs into: what a chunk should be, whether hybrid search is worth it, and how to tell a real change from noise. Each decision below comes with the measurement or example that settled it.

## What it does

The server exposes three tools:

| Tool | What it does |
|---|---|
| `buscar_norma` | Finds the provisions that best answer a question, optionally within one RBAC or amendment. |
| `explicar_requisito` | Reads a provision in full: its parent paragraphs for context, then the provision and every sub-item, in order. |
| `comparar_versoes` | Lists what changed between two amendments of an RBAC, and says which changes the regulation itself declares. |

The corpus has RBAC 121 (airline operations, amendments 24 and 25) and RBAC 135 (air taxi and on-demand operations, amendment 15): 8,581 citable provisions in all. I started with these two on purpose. RBAC 121 is the longest and most irregular document, and it was the only one with two recent amendments to compare. RBAC 135 checked that the parser was not tuned to a single layout. Adding another RBAC takes one entry in `data/manifest.yaml`.

## How it works

```mermaid
flowchart LR
    A[ANAC PDFs] --> B[Extract lines<br/>pdfplumber]
    B --> C[Parse into<br/>citable provisions]
    C --> D[(Postgres<br/>full-text + pgvector)]
    D --> E[Search, read,<br/>compare]
    E --> F[MCP server]
    F --> G[Claude Desktop,<br/>Cursor, VS Code]
```

1. **Download.** The manifest lists each PDF with its source URL, the resolution that issued it and a SHA-256 checksum, so a silently replaced file fails loudly instead of changing the corpus.
2. **Extract.** pdfplumber reads the text line by line, along with whether each line starts in bold, which is how section headings are told apart from their mentions in the table of contents. Page headers and footers are removed because they repeat on every page.
3. **Parse.** A small state machine turns the lines into provisions: one record per citable unit, with its section, its paragraph path such as `("a", "2")`, its own text, and the amendment notes attached to it. The result is written to `data/processed/*.jsonl`, which is committed, so a change in the parser shows up in the diff.
4. **Index.** Postgres stores each provision with a Portuguese full-text index and a 1024-dimension embedding from Voyage AI (`voyage-4`). Semantic search compares the question with every embedding, without an approximate index (decision 3).
5. **Serve.** The MCP server opens one database connection and one embedding client when it starts, and the three tools run on top of them.

## Engineering decisions

### 1. The unit of retrieval is a citable provision

Regulations are cited by paragraph, and a useful answer has to say which paragraph. Splitting the text every N tokens, the usual default, cuts across paragraphs and loses the citation. So the parser rebuilds the paragraph hierarchy instead, and every provision carries the citation it would have in a legal document.

That turned out to be most of the work, because the PDFs are not as regular as they look:

- `(i)`, `(v)` and `(x)` can be letters or roman numerals. The parser looks at the next marker to decide which reading continues the sequence.
- Cross-references wrap across lines. A paragraph ending in "conforme o parágrafo (a)" followed by a line starting with "(2) desta seção" is one reference, not a new paragraph.
- Sections have suffixes (`121.590a`), and appendices number their sections differently (`A135.1`, cited as `RBAC 135, A135.1`).

Lines the parser cannot place stay in the text of the current provision and are reported as warnings. Across the three documents there are 15, each one checked by hand. Every one of the 8,581 stored citations parses back to the RBAC, section and paragraph path it was built from.

To help search, each provision is indexed together with its section heading and its parent paragraphs. Item `(a)(2)` alone says "ter uma composição que facilite revisões"; with its context, it is clearly about the airline's manual system.

### 2. Search finds, a second tool reads the whole list

Search returns the provisions closest to the question, and a list rarely arrives whole. In the first test, asked how an airline's manual system must be organized, the model answered from items `(a)(1)` to `(a)(3)` of 121.135. It then noted that item `(a)(3)` ends in "e", so an item `(a)(4)` must exist, and wrote that it would not guess what it says. The search had not returned it, because "must not contradict Brazilian law" does not look like a question about organizing manuals.

The fix was a second tool rather than a bigger search result. `explicar_requisito` takes a citation and returns the provision with its parents and every sub-item, and its description tells the agent to use it after `buscar_norma` instead of guessing. With the same question, the model called `buscar_norma` once, then `explicar_requisito` four times, listed `(a)(4)`, and grouped the 30 items of 121.135(b) correctly.

### 3. Hybrid search, measured, lost to semantic search

I built hybrid search first: Postgres full-text search and vector search, merged by reciprocal rank fusion. That is the common recommendation, and the full-text side seemed likely to help with acronyms and codes. Then I built an evaluation (next section) to check, and the numbers said otherwise.

| Strategy | MRR, all 23 questions | Exact terms (10) | Paraphrases (13) |
|---|---|---|---|
| Lexical | 0.60 | 0.90 | 0.37 |
| **Semantic** | **0.94** | **0.93** | **0.95** |
| Hybrid | 0.88 | 0.87 | 0.90 |

Semantic search won in every slice, including the questions built around acronyms and codes such as MEL, TCAS, LOV and TSO C-118. The fusion did not just fail to help; it pulled correct answers down. Asked whether the captain can stop someone from boarding, semantic search put the answer (121.586) third. The full-text side matched unrelated provisions instead, because the regulation speaks of "refusing transport", and the fusion pushed the answer to seventh.

Weighting the lexical side less did not rescue it:

| Lexical weight in the fusion | MRR |
|---|---|
| 0 to 0.2 | 0.94 (same ranking as semantic alone) |
| 0.3 | 0.93 |
| 0.5 | 0.89 |
| 1.0 | 0.88 |

Two things explain it. Postgres full-text ranking counts matches but has no notion of how common a word is: "deve" appears in 58% of RBAC 121's provisions and counted as much as "manuais", until I removed it with a short stopword list. And the embedding model handles the acronyms well enough that the lexical side had little left to add.

So `search()` now defaults to semantic search. Hybrid and lexical remain available through a `strategy` parameter, and the evaluation keeps measuring all three, so the decision can be revisited if the corpus or the questions change. With 23 questions, the gap is three or four answers; the conclusion is "on this data, full-text search adds nothing", not "hybrid search never helps".

The same evaluation later caught a drop that no test would have. The embeddings had an HNSW index, the usual choice for vector search, which is approximate. On a freshly loaded database Postgres had no statistics yet and compared every vector, and the evaluation measured 0.94; once the hosted database updated its statistics on its own, the planner switched to the index and MRR fell to 0.93, with one answer gone from the top ten. With 8,581 vectors an exact scan costs about 13 ms more per query, so the index was dropped: the results no longer depend on the query plan, and a test keeps an approximate index from coming back. Indexes like HNSW pay off at hundreds of thousands of vectors, not thousands.

### 4. Comparing amendments without false alarms

Comparing the text of amendments 24 and 25 of RBAC 121, provision by provision, flagged 24 changes. Most were the two PDFs breaking lines in different places: "voá- la" against "voá-la", "(a)(3) (i)" against "(a)(3)(i)". Telling a user that 24 requirements changed would have been wrong, and in a regulatory tool a false alarm is as bad as a miss.

Normalizing those layout differences before comparing brought the count to 7. Then I used a second signal that is much more reliable: the regulation's own notes. Amendment 25 was issued by Resolução nº 801, and provisions it changed say so, as in "(Incluído pela Resolução nº 801, de 04.05.2026)". `comparar_versoes` marks a change as `declared` when its notes cite the resolution of the newer amendment.

Exactly two changes are declared: 121.568 and 121.568a, two new sections on runway surface conditions and reporting braking action. The other five are a section heading wrapped into the text and table columns extracted in a different order. The tool description explains the difference, and when asked what changed in amendment 25, the model reported the two new sections as certain and listed the other five separately, as differences to check.

### 5. Error messages written for the agent

The MCP SDK hides the message of any unexpected exception from the client, which is a sensible default, since it may contain internal details. But it also means that a helpful `ValueError` reaches the agent as a bare "Error executing tool". Expected failures are raised as `ToolError` instead, and their messages say what to do next: the citation format the tool expects, the amendments that are loaded, or a hint to find the provision with `buscar_norma` first. A test checks that each message actually reaches the client.

## Evaluation

The evaluation measures retrieval: for each question, is a provision that answers it among the first results? Each of the 23 questions in `evals/retrieval.yaml` lists the citations that answer it, and a result counts as a hit if it falls within one of them, so expecting `RBAC 121.135` accepts `RBAC 121.135(a)(2)`. The metrics are hit@1, hit@3 and hit@10, plus mean reciprocal rank (MRR), computed for each search strategy, overall and by question type.

Questions were written by picking a section at random, reading it, and asking what someone outside the field would ask, in their own words. I did not have a language model write them: a model that has just read the text tends to reuse its wording, which would favor full-text search and measure the generator rather than the search.

The evaluation earned its keep before it measured anything. The first time every strategy missed a question, the expected citation turned out to be wrong: a paragraph about the flow rate of portable oxygen concentrators, labeled as the answer to how long passenger oxygen must last. The search had found the right sections; the label had not.

Question embeddings are cached in `evals/query_vectors.json`, so the evaluation runs without an API key and with fixed inputs. `--min-mrr` turns it into a regression gate:

```bash
uv run python -m anac_rbacs.evals --offline --min-mrr 0.90
```

## Quick start

You need [uv](https://docs.astral.sh/uv/), Docker, and a [Voyage AI](https://www.voyageai.com/) API key in `.env` (see `.env.example`).

```bash
docker compose up -d --wait               # Postgres 17 with pgvector, on port 5433
uv run python -m anac_rbacs.download      # the PDFs listed in data/manifest.yaml
uv run python -m anac_rbacs.ingest        # PDFs -> data/processed/*.jsonl
uv run python -m anac_rbacs.indexing      # JSON Lines -> Postgres
uv run python -m anac_rbacs.embeddings    # add --slow on a Voyage account without a payment method
```

To skip the last step, which takes about two hours on a free Voyage account, load the published vectors instead:

```bash
gh release download embeddings-2026-12-14 --pattern embeddings.jsonl.gz --dir data
uv run python -m anac_rbacs.snapshot import --strict
```

Then try a search from the command line:

```bash
uv run python -m anac_rbacs.search "como deve ser organizado o sistema de manuais" --rbac 121
```

To use it from Claude Desktop, add the server to `claude_desktop_config.json` and restart the app. Use absolute paths: Claude Desktop does not read your shell profile, so a bare `uv` may not be found.

```json
{
  "mcpServers": {
    "anac-rbacs": {
      "command": "/absolute/path/to/uv",
      "args": ["--directory", "/absolute/path/to/anac-rbacs", "run", "python", "-m", "anac_rbacs.server"]
    }
  }
}
```

The `--directory` flag makes the server run from the project folder, where it finds `.env` with your API key.

## Deployment

The server also runs on Google Cloud Run in São Paulo, next to a Neon Postgres database in the same region, and is reached over MCP's streamable HTTP transport at `/mcp`:

- **Authentication.** Every request needs `Authorization: Bearer <token>`. Claude connectors, Claude Code and Cursor can all send a fixed header, so a static token is enough. The SDK's own auth support assumes an OAuth server and advertises it to clients, which would send them looking for a sign-in page that does not exist, so a small middleware checks the header instead, in constant time. The server refuses to start on anything but localhost without a token.
- **Connections.** Each tool call borrows a connection from a pool. Sharing one connection broke under parallel calls: with 8 threads, 171 of 200 searches failed because their transactions interleaved. With the pool, none did.
- **Cost.** The service scales to zero when idle and to at most one instance under load, which keeps it within Cloud Run's free allowance.
- **No API calls to set it up.** The database is loaded from the committed JSON Lines and the vector snapshot release, the same way CI does it.

[docs/deploy.md](docs/deploy.md) has the one-time setup, and `scripts/deploy.sh` builds and deploys a new version.

## Testing

```bash
uv run pytest
```

There are 127 tests. Tests that touch the database run inside a transaction that is rolled back afterwards, so they never leave data behind. No test calls an external API: a deterministic hashing embedder stands in for Voyage, and the MCP tools are tested through an in-process client, which exercises the same schema, validation and serialization a real agent goes through. Tests that need the original PDFs are marked `corpus` and skipped by default.

CI runs three jobs. The first runs ruff, mypy in strict mode and pytest against a pgvector container. The second builds the Docker image. The third rebuilds the whole corpus from `data/processed` and the embedding snapshot published as a [release](https://github.com/iscarvalho/anac-rbacs/releases), then runs the evaluation and fails if the MRR of the default search drops below 0.90. No API key is involved: vectors come from the snapshot and question vectors from the cache. Locally, tests that need the database are skipped when it is not running; in CI, a missing database fails the run instead, so it cannot pass by skipping half the suite.

## Limitations and next steps

- **Headings that wrap onto a second line** leak into the section's text (121.293, 121.413). This is a parser bug; fixing it means reprocessing and reindexing the corpus.
- **Tables come out with their columns in a different order** depending on the PDF (121.1115(f), 121.356). They are still searchable, but comparisons flag them as changed.
- **The evaluation is small.** With 23 questions, one question is worth about 0.04 of MRR. It also measures retrieval only, not the final answer the agent writes.
- **Three documents.** RBAC 91, which covers general operating rules including private flights, is the natural next addition: one of the evaluation questions asked about private flights, and today the answer is not in the corpus.
- **Search is rate-limited by the embedding API.** Each search embeds the question with Voyage AI, and an account without a payment method allows 3 requests per minute. An agent that searches several times for one question can hit that limit; the error it receives does not yet say so.

## License

MIT
