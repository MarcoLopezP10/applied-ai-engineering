# DocuChat

Ask questions about your PDFs. DocuChat answers only from your documents, cites the page of every claim, and says "I can't find this in the documents" when the answer is not there. This is v0: ingestion, semantic search, cited answers and a first eval on a 30-question golden set.

## What it does

- **Upload a PDF** (`POST /documents`). Text is extracted page by page, split into overlapping chunks of about 1,000 characters, embedded with Gemini and stored in PostgreSQL with pgvector.
- **Search by meaning** (`GET /search?q=...&k=5`). The question is embedded with the same model and the closest chunks come back, best first, with document, page and a score.
- **Ask a question** (`POST /ask`). The 5 closest chunks go to the LLM, numbered. It must answer only with them and cite them as `[1]`, `[2]`... The response has the answer, `found`, the cited chunks (`sources`) and every chunk it saw (`retrieved`). If the chunks do not contain the answer, it abstains.
- **List and delete documents** (`GET /documents`, `DELETE /documents/{id}`). Deleting a document deletes its chunks.
- **Nothing half-saved.** Embeddings are computed before anything is written, so a failed upload leaves the database as it was.
- **Clear errors.** Not a PDF → 400. PDF too large → 413. Scanned PDF with no text → 422. Gemini rate limit or outage → 503 with "try again in a minute", in about 2 minutes at most for `/ask`. The key never appears in logs or errors.

Real run (text shortened):

```
$ curl -s -F file=@bert.pdf localhost:8000/documents
{"id":3,"filename":"bert.pdf","pages":16,"chunks":83,"created_at":"2026-12-23T15:57:25.846123Z"}

$ curl -s -G localhost:8000/search --data-urlencode "q=What data was BERT pre-trained on?" -d k=1
[{"document_id":3,"document":"bert.pdf","page":5,"text":"BooksCorpus (800M words) (Zhu et al., 2015) and English Wikipedia (2,500M words). For Wikipedia we extract only the text passages...","score":0.794}]

$ curl -s localhost:8000/ask -H 'content-type: application/json' -d '{"question":"How many layers does the Transformer encoder have?"}'
{"answer":"The Transformer encoder is composed of a stack of N = 6 identical layers [1].","found":true,
 "sources":[{"n":1,"document":"attention-is-all-you-need.pdf","page":3,...}],"retrieved":[...5 chunks...]}

$ curl -s localhost:8000/ask -H 'content-type: application/json' -d '{"question":"Who won the 2010 FIFA World Cup?"}'
{"answer":"I can't find this in the documents.","found":false,"sources":[],"retrieved":[...]}
```

## How it works

```
INGESTION (once per PDF)                         QUESTION (every time)
PDF ─► pages (pypdf) ─► chunks per page          question ─► embedding (768 floats)
    ─► embeddings in batches of 50                       ─► ORDER BY embedding <=> question
    ─► documents + chunks tables (pgvector)                  LIMIT 5   (HNSW index)
                                                         ─► chunks numbered [1]..[5] + rules
                                                         ─► LLM: answer citing [n], or NOT_FOUND
                                                         ─► answer + cited chunks with their pages
```

| File | Responsibility |
|---|---|
| `app/config.py` | `Settings` (pydantic-settings): key as `SecretStr`, database URL, models, chunk sizes. `EMBEDDING_DIM = 768` |
| `app/db.py` | SQLAlchemy models `Document` and `Chunk`, the HNSW index, engine and `init_db` |
| `app/llm.py` | `embed()` (batches, checks and normalizes every vector) and `chat()` (rejects empty or cut answers), with shared retries on 429/5xx |
| `app/ingest.py` | `extract_pages`, `split_text` (chunking with overlap) and `ingest_pdf` |
| `app/retrieval.py` | `nearest_chunks()` builds the SQL (nearest neighbours first, then the join); `search()` runs it. Score = 1 − cosine distance |
| `app/generate.py` | The prompt, `build_context`, `extract_citations`, `is_abstention` and `answer()` |
| `app/main.py` | FastAPI app: endpoints, dependencies, error mapping |
| `evals/golden_set.jsonl` | 30 questions with the expected answer, document and page (5 are traps) |
| `evals/run_eval.py` | Runs the golden set through `answer()` and writes `evals/results/<date>.json` |
| `scripts/fetch_papers.py` | Downloads the 3 arXiv papers of the golden set into `docs/pdfs/` (not committed) |
| `scripts/bench_hnsw.py` | Exact search vs HNSW on 20,000 vectors: latency, build time, recall |
| `scripts/make_sample_pdf.py` | Builds `docs/sample.pdf`, a 3-page PDF to try the API |
| `tests/` | 137 tests: chunking, PDFs, Gemini clients (fake), config, generation, eval scoring, API and database on a throwaway pgvector database |

## Decisions and trade-offs

- **Chunks are made per page.** A chunk never crosses a page break, so every chunk has one page number to cite. The cost is a few short chunks at the end of pages.
- **1,000 characters with 150 of overlap**, cut at the last space. An idea that falls on a cut still appears whole in one of the two chunks, and words are never split.
- **768 dimensions, a constant, not a setting.** It is part of the schema (`vector(768)` and its index). Changing it means re-creating the table and re-embedding every document, so it should not be one environment variable away. HNSW in pgvector indexes up to 2,000 dimensions; `gemini-embedding-001` gives 3,072 by default and 768 when asked.
- **Vectors are normalized by us.** Gemini only normalizes the full 3,072-dimension output; at 768 the norm we measured was 0.58. Cosine distance does not care, but unit vectors make the score easy to read and let us switch to inner product later.
- **One index type: HNSW with `vector_cosine_ops`.** The operator class must match the operator in the query (`<=>`), or Postgres ignores the index. HNSW needs no training step, so it works on an empty table, unlike IVFFlat.
- **Retries live in our code, not in the SDK.** The free tier allows about 100 embedded texts per minute and the 429 response has no `Retry-After` header. Waits of 2, 4, 8, 16 and 32 s add up to just over a minute, enough for the quota to reset. Errors that will not change (400, 401, 403) are not retried.
- **Embeddings are a dependency of the endpoints**, so tests swap them for a fake with `app.dependency_overrides` and run the real API on a real database without a key.

- **The model answers a token, `NOT_FOUND`, to abstain.** The code turns it into the message and `found: false`. Matching a full sentence would break when the question is in another language.
- **Citations are checked, not trusted.** A citation to a chunk that does not exist (`[7]` with 5 chunks) is dropped. Chunks go inside `<fragments>` tags and the prompt says they are data, not instructions: a PDF can contain text that tries to steer the model.
- **No documents, no model call.** An empty database answers "not found" without spending a request.
- **One fixed chat model, no fallbacks.** A fallback chain answers more often, but then each eval question may be answered by a different model and the numbers stop being comparable. The model is a setting (`CHAT_MODEL`) and every eval result records which one answered.
- **A time budget for `/ask`.** Each chat attempt waits at most 30 s, and no retry starts after 90 s, so a stuck question fails in about 2 minutes instead of 7. Uploads keep the longer retries, because the embeddings quota resets every minute.
- **Nearest neighbours first, then the join.** With one flat `chunks JOIN documents ORDER BY distance`, whether HNSW is used depends on the planner's join costs: on our 223-chunk database it sorted every row even with sequential scans disabled. The subquery keeps the plan the same at any size, and a test checks the plan of the exact statement the app runs.

## Measured

On this laptop (Intel i3, 8 GB, Docker Desktop), December 2026.

**Real run** with three public arXiv papers (*Attention Is All You Need*, *BERT*, *RAG*; not in the repo) and `docs/sample.pdf`:

| PDF | Pages | Chunks | Upload time |
|---|:---:|:---:|:---:|
| sample.pdf | 3 | 3 | 0.8 s |
| Attention Is All You Need | 15 | 49 | 3.8 s |
| BERT | 16 | 83 | 35.3 s (one 429, retried) |
| RAG | 19 | 88 | 67.3 s (five 429s, retried) |

The slow uploads are the free-tier quota (about 100 texts per minute), not the code: BERT and RAG came right after the first two. RAG succeeded on the last retry, so on the free tier several large PDFs in a row can still end in a 503.

Search takes about 0.3 s, almost all of it the embedding of the question. 8 questions with a known answer page, k = 3: 7 had the answer page in the results, 6 of them in first place. The miss: "Which document collection does RAG retrieve from?" returned pages 3 and 5; the answer (a Wikipedia dump) is on page 4. A Spanish question found the right page of an English paper. Scores sit between 0.6 and 0.8 for good hits and around 0.47 for unrelated text, so they rank well but are not a reliable cut-off.

**Exact search vs HNSW** (`scripts/bench_hnsw.py`, 20,000 vectors, 50 queries, k = 5):

| Data | ef_search | Exact (median) | HNSW (median) | Speed-up | Recall@5 | Index build |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| clustered (like real embeddings) | 40 | 121.5 ms | 2.9 ms | 41.5x | 1.000 | 20.8 s |
| clustered | 100 | 113.8 ms | 5.1 ms | 22.3x | 1.000 | 25.9 s |
| uniform random (worst case) | 40 | 132.2 ms | 5.1 ms | 25.7x | 0.236 | 71.1 s |
| uniform random | 100 | 158.0 ms | 9.4 ms | 16.8x | 0.368 | 68.4 s |

HNSW turns a scan of every row into a few milliseconds. On data with structure it finds the same top 5 as the exact search. On uniform random vectors, where all points are almost equally far apart, it misses most true neighbours; a higher `ef_search` helps a little and costs time.

## Limits of v0

- Scanned PDFs (images) have no text and are rejected; there is no OCR.
- Upload is synchronous: the request waits for every embedding, from 4 s to over a minute on the free tier. A background job would be the next step.
- No authentication: every client sees every document. Fine for a local tool, not for a shared one.
- The schema is created with `create_all`, which never changes existing tables. Migrations (Alembic) come when the schema changes.
- The golden set has 30 questions over 3 papers: enough to catch big regressions, not to compare small changes (one question is 4 points of hit@5).
- `/ask` is slow when Gemini is overloaded: 11 to 82 s per question in December 2026, mostly timeouts and 503s that the retries recovered.
- The eval checks that the right page is retrieved and cited, not that the answer is right or that each sentence comes from the chunk it cites. One answer that missed the point passed every metric (see Evaluation). An LLM judge comes in week 12.

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), Docker and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
cd projects/02-docuchat
cp .env.example .env              # paste your key after GOOGLE_API_KEY= (a .env at the repo root also works)
docker compose up -d              # PostgreSQL 16 + pgvector on localhost:5433
uv run uvicorn app.main:app       # creates the tables on startup
```

Open http://localhost:8000/docs, or:

```bash
uv run python scripts/make_sample_pdf.py          # writes docs/sample.pdf
curl -s -F file=@docs/sample.pdf localhost:8000/documents
curl -s "localhost:8000/search?q=how+do+I+make+tomato+sauce&k=2"
curl -s localhost:8000/documents
curl -s localhost:8000/ask -H 'content-type: application/json' -d '{"question":"How do I make tomato sauce?"}'
curl -s -X DELETE localhost:8000/documents/1
```

## Evaluation

`evals/golden_set.jsonl` has 30 questions over the three arXiv papers, each with its expected answer, document and page: 8 definitions, 6 facts, 6 paraphrased questions, 5 that need two parts of a paper, and 5 traps (on-topic questions the papers do not answer, such as "What does it cost in US dollars to pre-train BERT?"). `evals/run_eval.py` runs every question through the same `answer()` as `/ask` and scores it:

| Metric | What it checks | Result |
|---|---|:---:|
| hit@5 | The expected page is among the 5 retrieved chunks (25 normal questions) | 25/25 (1.00) |
| cites_expected_page | The answer cites a chunk from that page | 25/25 (1.00) |
| answers_when_it_should | It answers instead of abstaining | 25/25 (1.00) |
| abstains_on_traps | It says "I can't find this" on the 5 traps | 5/5 (1.00) |

Run of 2026-12-27, commit `6f1ff9c`, chat model `gemini-3.1-flash-lite`, `gemini-embedding-001`, chunks of 1,000/150, k = 5. 0 API errors. Full results: `evals/results/2026-12-27.json`.

**What these numbers do not say.** The metrics check pages, not content. Reading the 25 answers by hand against the expected ones: 18 are correct and complete, 6 are correct but leave out a detail (for example the epsilon of Adam, or that the index chunks are 100 words), and 1 does not answer. "Which generator model does RAG use?" got a formula for the generator instead of "BART-large", although BART was in 2 of the 5 chunks it saw. That is a generation failure that every metric above counts as a pass. No answer stated a fact that is not in the papers.

**Why the score is so high.** The golden set is small and easy: three short papers, questions written by someone who had read the page, and no question that needs more than one document. A perfect score here means no big failure, not a good system. The next step is harder questions and an LLM judge that compares each answer with the expected one (week 12).

**Model.** The default chat model, `gemini-3.8-flash`, was returning 503 "high demand" and timeouts that day. `gemini-3.6-flash` answered the 10 manual questions (8 correct with the right pages, 2 traps abstained) and then hit its free-tier limit of 20 requests per day, too few for a 30-question run. The eval was run on `gemini-3.1-flash-lite`, and the results file records it. One run on one model: the numbers are comparable only with other runs on the same model.

## Tests

```bash
docker compose up -d     # without it, the database tests are skipped (CI requires them)
uv run pytest -q -rs
uv run ruff check . && uv run ruff format --check .
uv run python scripts/bench_hnsw.py --data clustered --rows 20000
```

The eval uses the real API: two calls per question (embedding and chat), 30 questions. It took under 3 minutes on `gemini-3.1-flash-lite`; a busy model can take much longer. Pick the model with `CHAT_MODEL`, and rerun only the questions that hit an API error with `--retry-errors`:

```bash
uv run python scripts/fetch_papers.py     # once
uv run python -m evals.run_eval           # ingests the papers if missing, writes evals/results/<date>.json
CHAT_MODEL=gemini-3.1-flash-lite uv run python -m evals.run_eval --retry-errors
```

The Gemini API is always faked in tests: no key, no network, no cost. Each database test gets its own temporary database, created and dropped by the fixture, so tests never touch your data.
