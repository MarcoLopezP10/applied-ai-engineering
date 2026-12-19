# Practice Log

Weekly exercises from my [AI Engineer roadmap](../README.md). Each folder contains the code written during that week.

---

## Week 1: Asynchronous Python and Pydantic

- [`async_data_fetcher.py`](semana1/async_data_fetcher.py): concurrent execution of simulated API calls with `asyncio.gather`, validating each response with Pydantic models.
- [`pr_asyncio.py`](semana1/pr_asyncio.py), [`pr_pydantic.py`](semana1/pr_pydantic.py): exercises on concurrency and data modeling.

## Week 2: REST APIs with FastAPI

- [`miniCRUD_API.py`](semana2/miniCRUD_API.py): full CRUD API (GET, POST, PUT, DELETE) with input validation, HTTP error handling and auto-generated OpenAPI documentation.
- [`helloworldAPI.py`](semana2/helloworldAPI.py), [`endpointsAPI.py`](semana2/endpointsAPI.py): introductory FastAPI endpoints.

## Week 3: Testing and version control

- [`testsCRUD-API.py`](semana3/testsCRUD-API.py): test suite for the Week 2 API using `pytest` and FastAPI's `TestClient`.
- [`simpleTests.py`](semana3/simpleTests.py): Pytest basics.
- Branch-based Git workflow.

## Week 4: LLM fundamentals

- [`chatbot.py`](semana4/chatbot.py): command-line chatbot with conversation memory and Markdown output (`rich`). Falls back to other Gemini models when one is overloaded (503), rate-limited (429) or times out.
- [`asistente_formal.py`](semana4/asistente_formal.py), [`asistente_casual.py`](semana4/asistente_casual.py), [`asistente_tecnico.py`](semana4/asistente_tecnico.py): the same question asked with three different system prompts, to compare how each one changes tone, length and structure.
- [`helloworldOpenAI.py`](semana4/helloworldOpenAI.py): first call to Gemini through the OpenAI SDK, reading the API key from `.env`.

## Week 5: Prompt engineering

- [`code_analyzer.py`](semana5/code_analyzer.py): analyzes Python code and returns a validated `CodeAnalysis` object (Pydantic). Uses role prompting, chain of thought and JSON output; if validation fails, it retries once with the error message.
- [`resultados.md`](semana5/resultados.md): comparison of temperature 0.2 vs 0.8 on three of my own files.
- [`prompt_library.md`](semana5/prompt_library.md): five prompting techniques with examples that worked and failed.

## Week 6: Tool calling

- [CLI AI Assistant](../projects/01-cli-ai-assistant): terminal assistant with tool calling (read files safely, current time), model fallback and streaming responses. Project in progress (finished in week 7).

## Week 7: Finishing the CLI AI Assistant

- [CLI AI Assistant](../projects/01-cli-ai-assistant): persistent history with `--reset` and safe trimming, configuration validated with `pydantic-settings`, 41 offline tests and latency measured against Gemini. Done except the demo GIF.

## Week 9: Docker, pgvector and embeddings

- [`api/`](semana9/api): the Week 2 API containerized (pinned requirements, non-root user, health check), with `/health` and `/db-check`. Fixes two Week 2 bugs: PUT and DELETE on an unknown id now return 404.
- [`docker-compose.yml`](semana9/docker-compose.yml): API + PostgreSQL (pgvector) with a health-checked start and a persistent volume.
- [`embeddings_demo.py`](semana9/embeddings_demo.py): semantic search over 20 sentences with Gemini embeddings (768 dimensions) and pgvector cosine distance. Validates every response and retries 429 and 503.
- [`NOTAS.md`](semana9/NOTAS.md): Docker in five ideas and the distances measured.
- Tests (48, including pgvector integration tests that skip without a database): `uv run pytest practice/semana9`.

---

## Running locally

From the repository root:

```bash
python -m venv .venv && source .venv/bin/activate
pip install fastapi uvicorn pydantic pytest httpx

# Week 2 API (docs at http://127.0.0.1:8000/docs)
uvicorn practice.semana2.miniCRUD_API:app --reload

# Week 3 tests
python -m pytest practice/semana3/testsCRUD-API.py
```

Week 4 needs a `GOOGLE_API_KEY` in a `.env` file at the repository root, and the dependencies from `pyproject.toml`:

```bash
uv sync
uv run python practice/semana4/chatbot.py
```
