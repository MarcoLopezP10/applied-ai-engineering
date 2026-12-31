# DocuChat v0 · notes

Answers to the week 10 questions, with what we measured.

## What happens to the chunks when a document is deleted?

They are deleted too, by two mechanisms that agree:

- **In the database:** `chunks.document_id` is a foreign key with `ON DELETE CASCADE` (`ForeignKey("documents.id", ondelete="CASCADE")` in `app/db.py`). `DELETE FROM documents WHERE id = 1` removes its chunks even if you run it by hand in `psql`.
- **In SQLAlchemy:** the `Document.chunks` relationship has `cascade="all, delete-orphan"`. Deleting a `Document` object also deletes its `Chunk` objects, and a chunk removed from `document.chunks` is deleted as an orphan instead of being left with no document.

`passive_deletes=True` tells SQLAlchemy to trust the database: on `session.delete(document)` it does not load every chunk only to delete it one by one; it sends one `DELETE` for the document and Postgres removes the chunks. With thousands of chunks per document, that is one statement instead of thousands.

Without `ondelete="CASCADE"`, a delete from outside the ORM would fail with a foreign key error. Without the ORM cascade, SQLAlchemy would try to set `document_id` to NULL, which the `NOT NULL` column rejects. `tests/test_api.py::test_delete_removes_the_document_and_its_chunks` checks that no chunk is left.

## Why is the vector size in the configuration and not written in `db.py`?

So there is one place that says "768", used by the three things that must agree:

1. the column type, `Vector(EMBEDDING_DIM)` in `app/db.py`;
2. the request to Gemini, `dimensions=EMBEDDING_DIM` in `app/llm.py`;
3. the check of every vector we receive, `shape == (EMBEDDING_DIM,)` in `app/llm.py`.

If the number were written in two places, one could change without the other, and the first insert would fail with `expected 768 dimensions, not 3072`.

We changed one thing from the guide: it is a module constant in `app/config.py`, **not** an environment variable. It is part of the schema. Postgres already has a `vector(768)` column and an index built on it; setting `EMBEDDING_DIM=1536` in `.env` would not change the table (`create_all` never alters existing tables). The app would start and fail on the first upload. Changing it is a migration: new column, re-embed every chunk, rebuild the index. A constant makes that a code change that goes through review.

## The HNSW index

`Index("chunks_embedding_hnsw", ..., postgresql_using="hnsw", postgresql_with={"m": 16, "ef_construction": 64}, postgresql_ops={"embedding": "vector_cosine_ops"})`

- **What it is.** A graph of the vectors in layers: few long links at the top, many short ones at the bottom. A search starts at the top, walks towards the question and goes down a layer each time it cannot get closer. It looks at a few hundred vectors instead of all of them.
- **`m = 16`:** links per node. More links → better recall, bigger index, slower build.
- **`ef_construction = 64`:** how many candidates are kept while building. Higher → better graph, slower build.
- **`hnsw.ef_search` (default 40):** how many candidates are kept while searching. It is set per session, not in the index. It also caps the results: an index scan returns at most `ef_search` rows, so `k` above 40 needs a higher `ef_search`. Our `k` stops at 20.
- **`vector_cosine_ops`** must match the operator in the query, `<=>` (cosine distance). With `vector_l2_ops`, a query ordered by `<=>` would not use the index.
- **Limit: 2,000 dimensions** for `vector`. That is why we ask Gemini for 768 instead of its default 3,072.
- **Approximate.** It can miss a true nearest neighbour. That is the trade: recall for speed.

### Seeing it in the plan

With a few hundred rows Postgres prefers a sequential scan (it is cheaper), so to see the index we forbid that:

```sql
SET enable_seqscan = off;
EXPLAIN ANALYZE
SELECT id FROM chunks ORDER BY embedding <=> (SELECT embedding FROM chunks LIMIT 1) LIMIT 5;
```

On the real database (223 chunks from 4 PDFs):

```
Limit  (cost=10000000453.81..10000000456.38 rows=5 width=12) (actual time=496.292..496.338 rows=5 loops=1)
  ...
  ->  Index Scan using chunks_embedding_hnsw on chunks  (cost=453.67..568.46 rows=223 width=12) (actual time=0.621..0.665 rows=5 loops=1)
        Order By: (embedding <=> $0)
JIT: ... Total 496.938 ms
Execution Time: 540.257 ms
```

The total said 540 ms, but 497 ms of it was JIT compilation: `enable_seqscan = off` adds a huge cost to sequential scans, the planner thinks the query is expensive and switches JIT on. The index scan itself took 0.7 ms.

### The query the app runs is not the guide's query

The guide's `EXPLAIN` checks `SELECT id FROM chunks ORDER BY ...`. The app also joins `documents` for the file name. Written as one flat join, on the same 223 chunks and with `enable_seqscan = off`, Postgres did not use HNSW: it read the chunks through `ix_chunks_document_id`, joined, and sorted all 223 rows. On 20,000 chunks with default settings the same flat query did use HNSW, so it was not broken, but whether the index is used depended on the join costs.

`app/retrieval.py::nearest_chunks` puts the nearest-neighbour step in a subquery over `chunks` alone and joins after it. `tests/test_db.py::test_the_app_search_query_uses_the_hnsw_index` runs `EXPLAIN` on that exact statement.

| Statement (223 chunks) | `enable_seqscan` | HNSW used | Execution |
|---|:---:|:---:|:---:|
| flat join | on | no | 1.9 ms |
| flat join | off | no | 2.1 ms |
| subquery, then join | on | no (seq scan is cheaper at this size) | 2.7 ms |
| subquery, then join | off | yes | 0.8 ms |

### Measured: exact search vs HNSW

`scripts/bench_hnsw.py`, 20,000 vectors of 768 dimensions, 50 queries, k = 5, on this laptop (Intel i3, 8 GB, Docker Desktop). Each run uses its own temporary database.

| Data | ef_search | Exact (median) | HNSW (median) | Speed-up | Recall@5 | Index build |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| clustered | 40 | 121.5 ms | 2.9 ms | 41.5x | 1.000 | 20.8 s |
| clustered | 100 | 113.8 ms | 5.1 ms | 22.3x | 1.000 | 25.9 s |
| uniform random | 40 | 132.2 ms | 5.1 ms | 25.7x | 0.236 | 71.1 s |
| uniform random | 100 | 158.0 ms | 9.4 ms | 16.8x | 0.368 | 68.4 s |

- The guide says "from hundreds of milliseconds to a few". Measured: from about 120 ms to 3–9 ms at 20,000 vectors.
- **Recall depends on the data.** Clustered vectors (points around 200 topics, queries near stored points) behave like real embeddings: HNSW found the exact top 5 every time. Uniform random vectors are the worst case: in 768 dimensions every point is almost equally far from every other, so the graph has no shortcuts to follow and recall falls to 0.24.
- **`ef_search` trades speed for recall.** From 40 to 100 on random data: recall 0.24 → 0.37, latency 5 → 9 ms.
- **The build is the cost.** 20 to 70 s for 20,000 vectors on this laptop, and every insert updates the graph. For a bulk load it is faster to load first and create the index after.
- **Under ~1,000 rows the index does not matter.** Postgres picks the sequential scan itself (see the table above), and that is the right choice.

## What the real run showed

- Free tier: about 100 embedded texts per minute. BERT (83 chunks) right after Attention (49) got one 429; RAG (88) needed all five retries, 2 + 4 + 8 + 16 + 32 = 62 s, and passed on the last one.
- `gemini-embedding-001` at 768 dimensions returned a vector of norm 0.58 (not normalized) and `index: None` for the first item. `app/llm.py` normalizes and only sorts by `index` when every item has one.
- 7 of 8 questions had the answer page in the top 3. A vague question ("Which document collection does RAG retrieve from?") missed it.
- A `.env` bug that tests did not catch: `find_dotenv` stops at the nearest `.env`, and `projects/.env` (an old file with Postgres variables) hid the key in the repo root `.env`. `app/config.py::env_files` now loads every `.env` from the current folder up, nearest wins per variable, with a test for this case.

## Week 11: cited answers and the first eval

### Ten questions by hand (`POST /ask`, `gemini-3.6-flash`, k = 5)

| Question | Found | Cited pages | Correct |
|---|:---:|---|:---:|
| How many layers does the Transformer encoder have? | yes | attention p3 | yes |
| Which optimizer was used to train the Transformer? | yes | attention p7 | yes |
| What are the two pre-training tasks of BERT? | yes | bert p2, p4 | yes |
| Which corpora was BERT pre-trained on? | yes | bert p5, p14 | yes |
| Which retriever does RAG use? | yes | rag p3, p5 | yes |
| Why do they shrink the dot products before applying the softmax? | yes | attention p4 | yes |
| How does the Transformer know the order of the words if it has no recurrence? | yes | attention p6 | yes |
| In the RAG paper, what plays the role of the non-parametric memory? | yes | rag p2, p1 | yes |
| Who won the 2010 FIFA World Cup? (trap) | no | – | yes, abstained |
| What BLEU score does GPT-4 get on WMT 2014 English-to-German? (trap) | no | – | yes, abstained |

No answer added a fact that is not in the papers. Latency was 11 to 82 s per question: the log showed 6 timeouts and 3 503s that day, all recovered by the retries.

### Eval v0 (2026-12-27, `gemini-3.1-flash-lite`)

hit@5 25/25, cites_expected_page 25/25, answers_when_it_should 25/25, abstains_on_traps 5/5, 0 API errors, under 3 minutes.

Failure classification. The script marks a failure as *search* (page not retrieved), *generation* (retrieved but not cited, or an abstention) or *error* (API). It found none. Reading the answers by hand:

| Case | Problem | Type |
|---|---|---|
| 7 "Which generator model does RAG use?" | Answers with the formula of the generator, never says BART-large. BART was in chunks 3 and 5 | generation, missed by the metrics |
| 6, 10, 11, 14, 16, 17 | Correct but leave out one detail of the expected answer (BERT-base encoders, epsilon, 100k steps, 100-word chunks, sine and cosine, value 0.1) | partial, not a failure for a user |
| – | No case where the golden set itself was wrong | golden set |

What this means: the page metrics are a floor (the system finds and cites the right place), not a measure of answer quality. The golden set is too easy to separate good from very good.

### Gemini that day

- `gemini-3.8-flash` (the default): 503 "high demand" and timeouts for hours.
- `gemini-3.6-flash`: worked, then 429 with quota `generate_content_free_tier_requests`, **limit 20 per day**. A 30-question eval cannot run on it in one day on the free tier.
- `gemini-3.1-flash-lite`: answered every question with two timeouts in the whole run.
- Before the fixes, a stuck `/ask` took about 7 minutes to return a 503 (SDK timeout 60 s × 6 attempts + 62 s of waits). Now each attempt waits 30 s and no retry starts after 90 s (about 2 minutes worst case); the eval allows 300 s because nobody is waiting on it.
- A daily-quota 429 is not retried: waiting a minute does not help. `/ask` says "daily quota is used up, try tomorrow" instead of "try again in a minute".

## Week 12: an LLM judge for correctness and faithfulness

### Choosing the judge (2026-12-28, free tier)

Each model got the same test: grade "It is Lyon." against "Paris" in JSON mode.

| Model | Result |
|---|---|
| `gemini-3.8-flash` (the guide's judge) | timeout (40 s) |
| `gemini-3.5-flash` | worked once, then timeouts at 30 s per attempt |
| `gemini-3.6-flash` | works (39 s), 20 requests a day |
| `gemini-3-flash-preview` | works (1–4 s), then **daily quota: limit 20**, in the middle of the first judge check (16 of 39 done) |
| `gemini-3.1-pro-preview`, `gemini-pro-latest` | 429 at once: free-tier limit **0** |
| `gemini-2.5-flash`, `gemini-2.5-pro` | 404 |
| `gemini-3.5-flash-lite` | works (about 3 s), did the 39 checks and the 30-question eval on the same day |

Asked for `{"score": 1, "reason": ...}` with no scale, every model that answered returned `"score": 0`: valid JSON, not a valid score. That is why the judge validates with Pydantic instead of trusting JSON mode.

The SDK's text for that 429 is only "Error code: 429". `describe_error` (app/llm.py) now adds "daily quota used up, limit 20 requests" from the response body.

Judge: `gemini-3.5-flash-lite`. It is not the answering model (`gemini-3.1-flash-lite`), and it is fixed in `JUDGE_MODEL`.

### Judge check (`evals/check_judge.py`)

39 hand-labelled cases: the 25 real answers of 2026-12-27 (24 graded 3, case 7 graded 1), 8 written answers (5 wrong, 3 half right) and 6 faithfulness cases (3 faithful, 3 not). The rubric grades what the question asks, so the 6 answers that left out a detail of the expected answer in week 11 (the epsilon of Adam, the 100-word index chunks...) are 3s: that detail was not asked.

Result: 39 of 39 agree, 0 errors. Its reasons match ours. Case 7: "describes the conditional probability distribution used for generation rather than specifying the actual generator model (such as BART-large)". The true-but-not-in-the-fragment case: unsupported claim "The GPUs were NVIDIA P100s."

### Eval (2026-12-28)

hit@5 1.00, cites_expected_page 1.00, answers_when_it_should 1.00, abstains_on_traps 1.00, correctness_mean 2.92 (24 × 3, 1 × 1), faithfulness_mean 1.00, 0 errors, 0 judge errors, 222 s. The log showed 3 per-minute 429s and 6 503s, all recovered by the retries.

### Five cases by hand against the judge

Picked with `random.seed(12)` from the 25 normal cases. For faithfulness, I read every claim against the text of the 5 chunks the model saw (same retrieval as in the run).

| id | My grade | Judge | Agree? | Why we disagree |
|---|:---:|:---:|:---:|---|
| 9 | 3, faithful | 3, 1.00 (1 claim) | yes | – |
| 12 | 3, faithful | 3, 1.00 (1 claim) | yes | – |
| 16 | 3, faithful | 3, 1.00 (2 claims) | yes | – |
| 17 | 3, faithful | 3, 1.00 (3 claims) | yes | – |
| 22 | 3, faithful | 3, 1.00 (2 claims) | yes | – |

0 disagreements, so no few-shot examples were added to the rubric (the guide adds them at 2 or more).

### What this does and does not show

- The judge catches the failure the page metrics missed (case 7: correctness 1, faithfulness 1.00, faithful but wrong).
- Faithfulness is 1.00 because this model copies the chunks almost word for word. The judge can say "not supported" (3 of 3 in the check), so the number is a measurement, not a judge that never says no.
- All the checks are clear-cut. The judge has not been tested on borderline answers, and that is where judges fail.
- Not stored yet: how many claims the judge found per answer. It would show at a glance whether faithfulness 1.00 means "5 claims, all supported" or "1 claim".

## Week 13: observability with Langfuse

### The four numbers (2026-12-31, `evals/trace_stats.py`)

33 questions: the 30 of the golden set in the `v1-base` run and 3 sent to `/ask`. Chat model `gemini-3.1-flash-lite`, k = 5, free tier.

| | |
|---|---|
| Mean latency per question | **1.0 s** (median 0.99 s, max 1.63 s) |
| Slowest step | **the LLM call**: 0.63 s mean, 63% of the time. Embedding the question 0.31 s, pgvector search 0.06 s |
| Mean tokens | **1,496 in, 44 out**. The prompt with 5 chunks is 1,251 to 2,012 tokens |
| Cost per question | **$0.00044** at paid-tier prices, about $0.44 per 1,000 questions. $0 on the free tier |

Prices: Gemini pricing page, read 2026-12-31. `gemini-3.1-flash-lite` $0.25 per million input tokens, $1.50 per million output tokens (thinking included). `gemini-embedding-001` $0.15 per million. Langfuse already had the price of `gemini-3.1-flash-lite`: its cost for one call (1,264 in, 3 out) was $0.0003205 = 1,264 × 0.25 / 10⁶ + 3 × 1.50 / 10⁶. So nothing had to be added in Settings → Models.

The embedding has no cost in Langfuse: through the OpenAI-compatible endpoint Gemini returns no token usage for embeddings. One question is a few tokens at $0.15 per million, so it is left out.

### Sorted by latency

| Question | Total | Embedding | Search | LLM |
|---|:---:|:---:|:---:|:---:|
| Which generator model does RAG use? | 1.63 s | 0.46 s | 0.27 s | 0.89 s |
| How can RAG's knowledge be updated without training the model again? | 1.30 s | 0.33 s | 0.03 s | 0.95 s |
| How do the decoder layers of the Transformer differ from the encoder layers? | 1.25 s | 0.40 s | 0.02 s | 0.82 s |

The LLM is the slowest step in all three. Search has a median of 35 ms (21 to 61 ms for 27 of the 33 questions); 4 queries took 0.16 to 0.28 s, still far below the LLM. In week 11 the same `/ask` took 11 to 82 s on a day when Gemini was overloaded: the traces would put all of that in the generation span, the place to look first.

### The experiment `v1-base`

`uv run python -m evals.experiment upload` created the dataset `docuchat-golden` with 30 items. A second upload left it at 30: item ids are fixed (`docuchat-golden-01`...), so the server updates them.

`run v1-base` (3 min 25 s, one question at a time): hit@5 1.00, cites_expected_page 1.00, answers_when_it_should 1.00, abstains_on_traps 1.00, correctness_mean 2.92 (24 × 3, 1 × 1), faithfulness_mean 1.00, 0 errors, 0 judge errors. The same numbers as the local eval of 2026-12-28, with the same models and the same `evaluate_case()`. The log showed 429s and a 503 from the judge, all recovered by the retries (0 judge errors).

Langfuse stored 138 scores: 30 `correct_behaviour`, 25 each of `hit_at_5`, `cites_expected_page`, `correctness` and `faithfulness`, and 8 on the run (the summary).

### What changed from the guide

The guide was written for the v3 SDK; the project uses `langfuse` 5.4.0.

- The host variable is `LANGFUSE_BASE_URL` in v5. `LANGFUSE_HOST` still works in our settings.
- Keys: Langfuse Cloud now lists every key under Organization Settings → API Keys. The SDK needs a **project** key (service account, scoped to the project); a user API key fails with 404 "Project not found". The public key of the new keys does not start with `pk-lf-`.
- `item.run()` is gone in v5: a run is `dataset.run_experiment(task=..., evaluators=..., run_evaluators=...)`. Its default `max_concurrency` is 50; we use 1.
- `ExperimentResult.dataset_run_url` is deprecated; `experiment_url` replaces it. The URL holds the project id, so it is printed and not saved in `evals/results/`.
- No `load_dotenv`: pydantic-settings already reads `.env`.
- Each `answer` span is the root of its trace (`is_root_observation`). In the API it has a parent id from a span the SDK does not export.
