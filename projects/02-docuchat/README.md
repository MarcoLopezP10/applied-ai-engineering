# DocuChat

Ask questions about your PDFs. DocuChat answers only from your documents, cites the page of every claim, and says "I can't find this in the documents" when the answer is not there. This is v0: ingestion, semantic search, cited answers, an eval on a 30-question golden set where an LLM judge grades each answer for correctness and faithfulness, a Langfuse trace of every question, and an experiment that chose the chunking and the model by quality, latency and cost.

## What it does

- **Upload a PDF** (`POST /documents`). Text is extracted page by page, split into chunks of whole sentences up to 1,000 characters (each repeating the last sentence of the one before), embedded with Gemini and stored in PostgreSQL with pgvector.
- **Search by meaning** (`GET /search?q=...&k=5`). The question is embedded with the same model and the closest chunks come back, best first, with document, page and a score.
- **Ask a question** (`POST /ask`). The 5 closest chunks go to the LLM, numbered. It must answer only with them and cite them as `[1]`, `[2]`... The response has the answer, `found`, the cited chunks (`sources`) and every chunk it saw (`retrieved`). If the chunks do not contain the answer, it abstains.
- **List and delete documents** (`GET /documents`, `DELETE /documents/{id}`). Each document says how it was chunked (`"chunking": "sentences/1000"`). Deleting a document deletes its chunks.
- **Nothing half-saved.** Embeddings are computed before anything is written, so a failed upload leaves the database as it was.
- **Every question is traced** in [Langfuse](https://langfuse.com) when its keys are set: the chunks it found, the prompt, the model, the tokens, the cost and how long each step took. Without keys, tracing is off and nothing else changes.
- **Clear errors.** Not a PDF → 400. PDF too large → 413. Scanned PDF with no text → 422. Gemini rate limit or outage → 503 with "try again in a minute", in about 2 minutes at most for `/ask`. The key never appears in logs or errors.

Real run (text shortened):

```
$ curl -s -F file=@bert.pdf localhost:8000/documents
{"id":3,"filename":"bert.pdf","pages":16,"chunks":83,"created_at":"2026-12-23T15:57:25.846123Z"}

$ curl -s -G localhost:8000/search --data-urlencode "q=What data was BERT pre-trained on?" -d k=1
[{"document_id":3,"document":"bert.pdf","page":5,"text":"BooksCorpus (800M words) (Zhu et al., 2015) and English Wikipedia (2,500M words). For Wikipedia we extract only the text passages...","score":0.794}]

$ curl -s localhost:8000/ask -H 'content-type: application/json' -d '{"question":"How many layers does the Transformer encoder have?"}'
{"answer":"The Transformer encoder is composed of a stack of N = 6 identical layers [1].","found":true,
 "sources":[{"n":1,"document":"attention-is-all-you-need.pdf","page":3,...}],"retrieved":[...5 chunks...],
 "usage":{"input_tokens":1293,"output_tokens":18}}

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
| `app/config.py` | `Settings` (pydantic-settings): key as `SecretStr`, database URL, models, chunk strategy and sizes, an optional other provider for the answers. `EMBEDDING_DIM = 768` |
| `app/db.py` | SQLAlchemy models `Document` (with its `chunking`) and `Chunk`, the HNSW index, engine and `init_db`, which also adds columns that older databases lack |
| `app/llm.py` | `embed()` (batches, checks and normalizes every vector) and `chat()` (rejects empty or cut answers, returns the text and its billed tokens), with shared retries on 429/5xx. `get_chat_client()` can point the answers at another OpenAI-compatible provider. The OpenAI client is Langfuse's wrapper, so every model call is recorded |
| `app/tracing.py` | `configure_tracing()`: Langfuse on with both keys, a silent disabled client without them; `flush_traces()` on shutdown |
| `app/ingest.py` | `extract_pages`, the two chunkers (`split_sentences`, the default, and `split_text`), `split_page` (picks one from `CHUNK_STRATEGY`) and `ingest_pdf` |
| `app/retrieval.py` | `nearest_chunks()` builds the SQL (nearest neighbours first, then the join); `search()` runs it. Score = 1 − cosine distance |
| `app/generate.py` | The prompt, `build_context`, `extract_citations`, `is_abstention` and `answer()` |
| `app/main.py` | FastAPI app: endpoints, dependencies, error mapping |
| `evals/golden_set.jsonl` | 30 questions with the expected answer, document and page (5 are traps) |
| `evals/run_eval.py` | Runs the golden set through `answer()`, asks the judge, measures latency (p50, p95), tokens and cost, and writes `evals/results/<date>-<chunking>-<model>.json` |
| `evals/prices.py` | Paid-tier prices of the measured chat models, with the date they were read. A model not listed gets no cost |
| `evals/judge.py` | The LLM judge: rubrics, Pydantic models for its JSON, one retry with the validation error |
| `evals/check_judge.py`, `evals/judge_check.jsonl` | Compares the judge with 39 hand-labelled answers; writes `evals/judge_checks/<date>.json` |
| `evals/experiment.py` | The golden set as the Langfuse dataset `docuchat-golden` (`upload`) and named runs over it (`run v1-base`), with the eval's metrics as scores |
| `evals/trace_stats.py` | Reads the traces back: latency per question and per step, tokens and cost per question |
| `scripts/fetch_papers.py` | Downloads the 3 arXiv papers of the golden set into `docs/pdfs/` (not committed) |
| `scripts/ingest_folder.py` | Ingests every PDF of a folder into the configured database, skipping those already stored |
| `scripts/bench_hnsw.py` | Exact search vs HNSW on 20,000 vectors: latency, build time, recall |
| `scripts/make_sample_pdf.py` | Builds `docs/sample.pdf`, a 3-page PDF to try the API |
| `tests/` | 248 tests: both chunkers, PDFs, Gemini clients (fake), config, generation, eval scoring, the judge (scripted), tracing (spans kept in memory), the Langfuse experiment (tracing off), API and database on a throwaway pgvector database |

## Decisions and trade-offs

- **Chunks are made per page.** A chunk never crosses a page break, so every chunk has one page number to cite. The cost is a few short chunks at the end of pages.
- **Whole sentences up to 1,000 characters, chosen by an experiment** (see Experiments). Each chunk repeats the last sentence of the one before, so an idea on the border appears whole in one of them. A sentence longer than a chunk is cut by characters. The first chunker, 1,000 characters with 150 of overlap cut at the last space, stays behind `CHUNK_STRATEGY=characters`: it gave the same quality with 9% more tokens.
- **The answer model can change; the judge and the embeddings cannot.** `CHAT_BASE_URL` sends only the answers to another OpenAI-compatible provider (Ollama, for one). Embeddings live in the database, and scores from two judges are not comparable, so both stay on Gemini.
- **Every document records its chunking, and the eval refuses a mixed database.** Search covers every document, so a result that says "sentences" on a database holding some character chunks would measure a mix. The check runs before the eval ingests anything, so it cannot create the mix itself.
- **Output tokens are total minus input.** Gemma on the Gemini API counted 5 `completion_tokens` in a call whose total was 702: the thinking was left out of the count but is billed as output.
- **768 dimensions, a constant, not a setting.** It is part of the schema (`vector(768)` and its index). Changing it means re-creating the table and re-embedding every document, so it should not be one environment variable away. HNSW in pgvector indexes up to 2,000 dimensions; `gemini-embedding-001` gives 3,072 by default and 768 when asked.
- **Vectors are normalized by us.** Gemini only normalizes the full 3,072-dimension output; at 768 the norm we measured was 0.58. Cosine distance does not care, but unit vectors make the score easy to read and let us switch to inner product later.
- **One index type: HNSW with `vector_cosine_ops`.** The operator class must match the operator in the query (`<=>`), or Postgres ignores the index. HNSW needs no training step, so it works on an empty table, unlike IVFFlat.
- **Retries live in our code, not in the SDK.** The free tier allows about 100 embedded texts per minute and the 429 response has no `Retry-After` header. Waits of 2, 4, 8, 16 and 32 s add up to just over a minute, enough for the quota to reset. Errors that will not change (400, 401, 403) are not retried.
- **Embeddings are a dependency of the endpoints**, so tests swap them for a fake with `app.dependency_overrides` and run the real API on a real database without a key.

- **The model answers a token, `NOT_FOUND`, to abstain.** The code turns it into the message and `found: false`. Matching a full sentence would break when the question is in another language.
- **Citations are checked, not trusted.** A citation to a chunk that does not exist (`[7]` with 5 chunks) is dropped. Chunks go inside `<fragments>` tags and the prompt says they are data, not instructions: a PDF can contain text that tries to steer the model.
- **No documents, no model call.** An empty database answers "not found" without spending a request.
- **One fixed chat model, no fallbacks.** A fallback chain answers more often, but then each eval question may be answered by a different model and the numbers stop being comparable. The model is a setting (`CHAT_MODEL`) and every eval result records which one answered.
- **The judge is a fixed model, and not the one that answers.** Grades from two judges are not comparable, and a model tends to grade its own answers higher. The judge is its own setting (`JUDGE_MODEL`), runs at temperature 0, and every result records it; reruns refuse to mix two judges.
- **The judge's JSON is validated, not trusted.** JSON mode only promises a JSON object: asked for a score without a scale, every model we tried answered `"score": 0`. Pydantic checks the fields (`score` must be 1, 2 or 3, at least one claim), and an invalid answer gets one retry with the error.
- **The judge was checked before its numbers were used.** `evals/check_judge.py` runs it on 39 answers with a hand-given verdict. 14 of them were written by hand (8 wrong or half-right answers, 6 faithfulness cases), because a judge that gives 3 to everything would agree with 24 of the 25 real answers.
- **A time budget for `/ask`.** Each chat attempt waits at most 30 s, and no retry starts after 90 s, so a stuck question fails in about 2 minutes instead of 7. Uploads keep the longer retries, because the embeddings quota resets every minute.
- **Tracing is opt-in and cannot break a request.** With no keys the app registers a disabled Langfuse client, so tests and a fresh clone run with no account and no warnings. The spans record what explains an answer (question, k, number of texts embedded), not the 768 floats of every vector.
- **One eval, two places to run it.** `evals/run_eval.py` and the Langfuse experiment call the same `evaluate_case()`, so a run in Langfuse and a local results file give the same numbers. The experiment runs one question at a time (the SDK's default is 50 at once, far over the free tier's per-minute limit).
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
- The schema is created with `create_all`, which never changes existing tables. The one column added since (`documents.chunking`) is added by `init_db` with `ADD COLUMN IF NOT EXISTS`; a real schema change (a rename, a new type) calls for Alembic.
- The golden set has 30 questions over 3 papers: enough to catch big regressions, not to compare small changes (one question is 4 points of hit@5). In the experiment every configuration tied on quality.
- Changing `CHUNK_STRATEGY` leaves stored documents as they were, so one database can hold both chunkings. Search works on it, but the eval refuses it (see Decisions). Documents ingested before week 14 have `chunking: null`.
- `/ask` is slow when Gemini is overloaded: 11 to 82 s per question in December 2026, mostly timeouts and 503s that the retries recovered.
- The judge checks each claim against all 5 chunks, not against the one it cites: an answer that cites `[2]` for a sentence from `[4]` still counts as faithful.
- Traces send every question, its chunks and the answer to Langfuse Cloud. Fine for public papers; private documents would need a self-hosted Langfuse or masking.
- The free tier is the bottleneck: about 20 requests a day for the flash models and 0 for Pro, so the judge is a lite model. A judge is only as good as its check set, and ours has no borderline cases yet.

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), Docker and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
cd projects/02-docuchat
cp .env.example .env              # paste your key after GOOGLE_API_KEY= (a .env at the repo root also works)
docker compose up -d              # PostgreSQL 16 + pgvector on localhost:5433
uv run uvicorn app.main:app       # creates the tables on startup
```

To trace every question, create a project in [Langfuse Cloud](https://cloud.langfuse.com) and add its project API key to `.env` (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` if it is not the EU region).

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

`evals/golden_set.jsonl` has 30 questions over the three arXiv papers, each with its expected answer, document and page: 8 definitions, 6 facts, 6 paraphrased questions, 5 that need two parts of a paper, and 5 traps (on-topic questions the papers do not answer, such as "What does it cost in US dollars to pre-train BERT?"). `evals/run_eval.py` runs every question through the same `answer()` as `/ask`, scores the pages, and asks an LLM judge (`evals/judge.py`) to grade each answer to a normal question:

| Metric | What it checks | 2026-12-27 | 2026-12-28 |
|---|---|:---:|:---:|
| hit@5 | The expected page is among the 5 retrieved chunks (25 normal questions) | 1.00 | 1.00 |
| cites_expected_page | The answer cites a chunk from that page | 1.00 | 1.00 |
| answers_when_it_should | It answers instead of abstaining | 1.00 | 1.00 |
| abstains_on_traps | It says "I can't find this" on the 5 traps | 1.00 | 1.00 |
| correctness_mean | Judge, 1 to 3: does the answer give what the question asks, compared with the expected answer? | – | 2.92 (24 × 3, 1 × 1) |
| faithfulness_mean | Judge, 0 to 1: share of the answer's claims that the 5 chunks support | – | 1.00 |

Both runs: chat model `gemini-3.1-flash-lite`, `gemini-embedding-001`, chunks of 1,000/150, k = 5, 0 API errors. Judge: `gemini-3.5-flash-lite` at temperature 0. The second run took under 4 minutes. Full results: `evals/results/`.

**What the judge found.** The one answer graded 1 is the failure the page metrics missed in the first run. Asked "Which generator model does RAG use?", the model again gave the formula of the generator instead of "BART-large". Judge: "describes the mathematical formulation of the generator rather than naming the specific generator model (BART-large)". It is faithful (1.00: everything it says is in the chunks) but not correct, the case the two metrics exist to tell apart.

**Can the judge be trusted?** Two checks before using its numbers:

- `evals/check_judge.py`: 39 answers with a hand-given verdict. They are the 25 real answers of 2026-12-27 (24 graded 3, case 7 graded 1), 8 answers written to be wrong or half right (12 layers instead of 6, RAG-Sequence and RAG-Token swapped, BooksCorpus left out...), and 6 small faithfulness cases (an added claim, a contradiction, a true fact the fragment does not state). The judge agreed on 39 of 39, and its reasons were the right ones (`evals/judge_checks/2026-12-28.json`).
- 5 cases of the new run picked at random (seed 12: cases 9, 12, 16, 17, 22), graded by hand against the expected answer and the text of the 5 chunks: 5 of 5 agree. The judge split each answer into 1 to 3 claims, all in the chunks.

The checks are clear-cut cases. They show the judge catches plain mistakes, not that it is right on borderline answers.

**Why faithfulness is 1.00.** `gemini-3.1-flash-lite` answers almost word for word from the chunks, so there is little to add or invent. The judge does flag unsupported claims when they exist (3 of 3 in the check), so 1.00 is a measurement, not a judge that cannot say no. A model that paraphrases more is where this number will matter.

**Why the scores are so high.** The golden set is small and easy: three short papers, questions written by someone who had read the page, and none that needs more than one document. One question is 4 points of hit@5. A perfect score means no big failure, not a good system. Harder questions are the next step for the eval.

**Models.** The default chat model then, `gemini-3.8-flash`, timed out on both days, so both runs used `gemini-3.1-flash-lite`; the results file records it. The guide's judge was also `gemini-3.8-flash`. The free tier allowed only 20 requests a day to `gemini-3.6-flash` and to `gemini-3-flash-preview` (the second ran out in the middle of the judge check), the Pro models have a limit of 0, and an eval needs about 50 judge calls. `gemini-3.5-flash-lite` is a different model from the one that answers, handled the 39 checks and the eval in one day, and agreed with every hand label. Since the experiment below, the default is `gemini-3.1-flash-lite`.

## Observability

Each `/ask` is one Langfuse trace: the question and k, the chunks found, the prompt sent to the model and its answer, with the time, tokens and cost of every step. A real trace (2026-12-31):

![A DocuChat trace in Langfuse: answer, search, embed, the embedding call and the generation, with the question as input and the cited answer as output](docs/traza.png)

```
answer                1.20 s   question, k = 5
├─ search             0.65 s   the 5 chunks, with document, page and score
│  └─ embed           0.56 s   1 text, gemini-embedding-001
│     └─ embedding    0.45 s
└─ generation         0.54 s   gemini-3.1-flash-lite, 1,437 tokens in, 17 out, $0.00038
```

Read back with `evals/trace_stats.py` over 33 questions (30 of the golden set, 3 sent to `/ask`), `gemini-3.1-flash-lite`, k = 5:

| | |
|---|---|
| Latency per question | 1.0 s mean, 1.6 s max |
| Mean time per step | LLM 0.63 s · embedding the question 0.31 s · pgvector search 0.06 s (median 35 ms) |
| Slowest step | the LLM call, 63% of the time |
| Tokens per question | 1,496 in (1,251 to 2,012: almost all of it the 5 chunks), 44 out |
| Cost per question | $0.00044 at paid-tier prices ($0.25 in, $1.50 out per million tokens), about $0.44 per 1,000 questions. $0 on the free tier |

The cost is Langfuse's, which knows the price of `gemini-3.1-flash-lite`; the script gives the same number from the official prices. The embedding is left out: Gemini reports no tokens for it. These are a quiet day's numbers: in December the same `/ask` took 11 to 82 s while Gemini was overloaded, and that time is all in the generation span.

**Datasets and runs.** `evals/experiment.py upload` puts the golden set in Langfuse as the dataset `docuchat-golden` (30 items, fixed ids, so uploading again updates instead of copying). `run <name>` answers every item with the same `evaluate_case()` as the local eval, links each trace to its item, and sends the scores: `correct_behaviour`, `hit_at_5`, `cites_expected_page`, and the judge's `correctness` and `faithfulness` with its reason as the comment. The run itself gets the summary, so two runs can be compared side by side. The first run, `v1-base` (2026-12-31): hit@5 1.00, cites_expected_page 1.00, abstains_on_traps 1.00, correctness 2.92, faithfulness 1.00, 0 errors, 3 min 25 s, the same as the local eval of 2026-12-28.

## Experiments

Two design decisions made with data (2027-01-01): how to chunk the documents and which model writes the answers. One thing changes per run; the 30 questions, the judge (`gemini-3.5-flash-lite`), the embeddings and k = 5 stay the same. Each run is also a Langfuse run over the dataset `docuchat-golden`, so the four can be compared side by side there.

| Run | Chunking | Model | hit@5 | Correctness (1-3) | Faithfulness | Abstains on traps | p50 (s) | p95 (s) | Cost/question |
|---|---|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| A | chars 1000/150 | gemini-3.1-flash-lite | 1.00 | 2.92 | 1.00 | 1.00 | 0.87 | 1.23 | $0.00045 |
| A2 | A again, to measure noise | gemini-3.1-flash-lite | 1.00 | 2.92 | 1.00 | 1.00 | 0.91 | 1.20 | $0.00045 |
| B | sentences ≤ 1000, 1-sentence overlap | gemini-3.1-flash-lite | 1.00 | 2.92 | 1.00 | 1.00 | 0.81 | 1.25 | $0.00041 |
| C | sentences (from B) | gemini-3.5-flash-lite | 1.00 | 2.92 | 1.00 | 1.00 | 3.50 | 6.84 | $0.00051 |

**Decision:** sentence chunking and `gemini-3.1-flash-lite`, now the defaults in `app/config.py`. Quality tied in all four runs, so cost and speed decide: sentences cost 9% less than characters for the same answers, and `gemini-3.5-flash-lite` was 4x slower at p50 and 25% more expensive for no gain.

How to read it:

- **The only quality differences are two questions.** Case 7 ("Which generator model does RAG use?") gets the formula instead of "BART-large" in A and A2, and an abstention in B and C: correctness 1 either way, but not answering is the safer failure. In C, case 19 is right but cites pages 8 and 2 instead of 7 (cites_expected_page 0.92, against 0.96 for B and 1.00 for A).
- **A2 sets the noise.** Rerunning A changed the wording of 9 of 30 answers, no score, and p50 by 4%. So B's 7% lower p50 is noise; its 9% fewer input tokens (1,371 against 1,506) are not, since the same chunks give the same prompt every time.
- **C is slow because the model is.** In the Langfuse traces of the four runs, the 228 successful calls to `gemini-3.5-flash-lite` (the judge in every run, the answers in C) took a median of 3.06 s and at most 5.26 s; the 91 to `gemini-3.1-flash-lite` took a median of 0.55 s. 45 more calls to `gemini-3.5-flash-lite` failed and were retried. So C's slowest question, 34.8 s, was retries; that is the max, above the p95.
- **C's model is also the judge**, so it may grade its own answers kindly. It did not win anyway, and hit@5, citations, traps, latency and cost do not depend on the judge.
- **Why not a cheaper model.** `gemini-2.5-flash-lite` ($0.10/$0.40) answers 404, "no longer available to new users". Gemma 4 on the Gemini API writes its reasoning into the answer (`<thought>...`), which breaks citations and abstention, and took 43 s for "say hi". `gemini-flash-lite-latest` is an alias that can change model under a running experiment. Ollama was not tried; `CHAT_BASE_URL` and `CHAT_API_KEY` are there for it.
- **Latency is the answer alone**: search and the model, retries included, without the judge. Cost is at Gemini's paid-tier prices read on 2027-01-01 (`evals/prices.py`); on the free tier it is $0. With `CHAT_BASE_URL` set the cost is unknown: another provider can charge otherwise for a model of the same name.
- **The choice has a date.** Google lists `gemini-3.1-flash-lite` as deprecated, shutting down on 7 May 2027 at the earliest, with `gemini-3.5-flash-lite` as the replacement. Run C is the measurement to repeat before then.

To repeat it (about 20 minutes with the judge, ingestion included; needs the Langfuse keys for `experiment`, or use `evals.run_eval` with the same variables):

```bash
docker compose exec db psql -U docuchat -c "CREATE DATABASE docuchat_chars"
export DATABASE_URL=postgresql+psycopg://docuchat:docuchat@localhost:5433/docuchat_chars
CHUNK_STRATEGY=characters uv run python -m scripts.ingest_folder
CHUNK_STRATEGY=characters uv run python -m scripts.ingest_folder docs   # sample.pdf: the runs had it too
CHUNK_STRATEGY=characters uv run python -m evals.experiment run A-characters
unset DATABASE_URL                                      # the default database, chunked by sentences
uv run python -m scripts.ingest_folder
uv run python -m scripts.ingest_folder docs
uv run python -m evals.experiment run B-sentences
CHAT_MODEL=gemini-3.5-flash-lite uv run python -m evals.experiment run C-sentences-3.5-lite
```

## Tests

```bash
docker compose up -d     # without it, the database tests are skipped (CI requires them)
uv run pytest -q -rs
uv run ruff check . && uv run ruff format --check .
uv run python scripts/bench_hnsw.py --data clustered --rows 20000
```

The eval uses the real API: up to four calls per question (embedding, answer, and two judge calls). It takes 3 to 4 minutes on `gemini-3.1-flash-lite`, 5 on `gemini-3.5-flash-lite`; a busy model can take much longer. Pick the models with `CHAT_MODEL` and `JUDGE_MODEL`, and rerun only the questions whose answer or judge call failed with `--retry-errors`:

```bash
uv run python scripts/fetch_papers.py     # once
uv run python -m evals.check_judge        # the judge against 39 hand labels (no database needed)
uv run python -m evals.run_eval               # writes evals/results/<date>-<chunking>-<model>.json
uv run python -m evals.run_eval --retry-errors
uv run python -m evals.run_eval --no-judge   # page metrics only, two calls per question
```

With the Langfuse keys set:

```bash
uv run python -m evals.experiment upload                                   # dataset docuchat-golden, 30 items
uv run python -m evals.experiment run v1-base       # also writes evals/results/<date>-v1-base.json
uv run python -m evals.trace_stats --since 2026-12-31                      # latency, tokens and cost per question
```

The Gemini API is always faked in tests: no key, no network, no cost. Each database test gets its own temporary database, created and dropped by the fixture, so tests never touch your data.
