# CLI AI Assistant

A terminal assistant that chats with you, decides on its own when to use local tools (read a file, check the time) and streams its answers. Built with Gemini through the OpenAI SDK.

> Status: in progress. Week 6 built the tool calling loop and streaming. Week 7 adds persistent history, typed configuration and a demo GIF.

## What it does

```
$ uv run --project projects/01-cli-ai-assistant assistant chat
You: Summarize practice/semana2/miniCRUD_API.py in 3 points
Assistant:
→ read_file({"path":"practice/semana2/miniCRUD_API.py"})
1. Data model: a Pydantic `Task` with id, title, description and completed...
2. In-memory storage in a dict, with ids from uuid4...
3. CRUD endpoints with FastAPI (GET with 404 handling, POST, PUT, DELETE)...

You: Read ../../.env
Assistant:
→ read_file({"path":"../../.env"})
I'm not allowed to read files outside the current directory.
```

## How it works

```
 user ──► history ──► complete(history, TOOLS) ──► model
                              ▲                      │
                              │          text? ──────┴──► print, done
                              │          tool_calls?
                              │                      ▼
                              └── role "tool" ◄── run_tool(name, args)
                                   results        (max 3 rounds)
```

The model never runs anything. It replies with a request ("call `read_file` with `path=...`"); our code runs it, appends the result to the history as a `tool` message and calls the model again, until it answers with text.

| File | Responsibility |
|---|---|
| `src/cli_assistant/llm.py` | Gemini client (created lazily) with fallback models on 503/429/timeouts |
| `src/cli_assistant/tools.py` | The tools, their JSON Schema and `run_tool`, which never raises |
| `src/cli_assistant/agent.py` | The tool calling loop and stream reassembly, with no UI code |
| `src/cli_assistant/main.py` | Typer CLI and Rich output |
| `tests/` | 21 tests with a fake LLM: no key, no network, no cost |

## Decisions and trade-offs

- **The loop is separate from the UI.** `agent.respond()` takes callbacks to show text and tool calls, so it can be tested with a scripted fake model.
- **Guardrail on `read_file`.** It resolves the path (`..` and symlinks included) and refuses anything outside the current directory. The tool only accepts `path`: since the model's arguments are passed as-is, exposing the base directory as a parameter would let the model change it.
- **Errors go back to the model as text.** A bad argument becomes a tool result the model can correct, not a crash.
- **Lazy client.** The OpenAI SDK raises if the key is missing at construction time, so the client is built on first use and importing the package never needs a key.
- **Max 3 tool rounds** per question, to stop loops that would burn quota.
- **ISO dates.** `current_time` returns `2026-12-09 18:03 (Wednesday)`. The first version returned `09/12/2026` and the model read it as September 12.

## What failed (and the fix)

The first real run against Gemini failed with `400: Function call is missing a thought_signature`. Gemini attaches a `thought_signature` to each tool call in a non-standard `extra_content` field, and it must be sent back unchanged in the next request. The loop rebuilt tool calls from `id`, `name` and `arguments` only, so the signature was lost.

The same run showed a second issue: when streaming, Gemini sends `index=None` on tool call pieces, while OpenAI numbers them. Grouping by `index or 0` merged two parallel calls into one (`read_filecurrent_time`). Pieces are now grouped by `index` when present and by `id` otherwise. Both cases have regression tests in `tests/test_agent.py`.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and a `GOOGLE_API_KEY` in the `.env` at the repo root (see `.env.example`). From the repo root, so the assistant can read the repo files:

```bash
uv run --project projects/01-cli-ai-assistant assistant chat              # streaming
uv run --project projects/01-cli-ai-assistant assistant chat --no-stream  # whole answers
```

Tests and linting, from this folder:

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## Metrics

Pending (week 7): latency per answer, tokens per question and a demo GIF.
