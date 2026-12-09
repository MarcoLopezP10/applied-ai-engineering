# CLI AI Assistant

A terminal assistant that chats with you, decides on its own when to use local tools (read a file, check the time), streams its answers and remembers the conversation between sessions. Built with Gemini through the OpenAI SDK.

<p align="center"><img src="../../docs/demo.gif" alt="CLI AI Assistant demo: a normal question, read_file on README.md and a blocked read of ../../.env" width="800"></p>

## What it does

- **Tool calling:** reads files from the current folder (sandboxed) and tells the time. The model decides when.
- **Streaming** answers wrapped on word boundaries, or whole answers with `--no-stream`.
- **Cut answers are retried once.** A timeout or a stream that ends early shows a warning and asks again; an incomplete answer is never saved.
- **Persistent history** in `~/.cli_assistant/history.json`; `--reset` starts over. The context is trimmed to the last 40 messages.
- **Model fallback** when one is overloaded (503), rate-limited (429) or times out.
- **Validated configuration:** without `GOOGLE_API_KEY` (or with an empty one) it stops at startup with a clear message.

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
   ▲          ▲                                     │
   │          │                    text? ───────────┴──► print, save history
   │          │                    tool_calls?
   │          │                                     ▼
   │          └── role "tool" results ◄── run_tool(name, args)   (max 3 rounds)
   │
 ~/.cli_assistant/history.json (load at start, trim, save after each turn)
```

The model never runs anything. It replies with a request ("call `read_file` with `path=...`"); our code runs it, appends the result to the history as a `tool` message and calls the model again, until it answers with text.

| File | Responsibility |
|---|---|
| `src/cli_assistant/config.py` | `Settings` (pydantic-settings): key as `SecretStr`, models, history path and size |
| `src/cli_assistant/llm.py` | Gemini client (created lazily) with fallback models |
| `src/cli_assistant/tools.py` | The tools, their JSON Schema and `run_tool`, which never raises |
| `src/cli_assistant/agent.py` | The tool calling loop, stream reassembly and the retry of cut answers, with no UI code |
| `src/cli_assistant/history.py` | Load/save (atomic)/clear the conversation and trim it safely |
| `src/cli_assistant/wrap.py` | `WordWrapper`: line breaks between words in streamed text |
| `src/cli_assistant/main.py` | Typer CLI and Rich output |
| `tests/` | 58 tests with a fake LLM: no key, no network, no cost |

## Decisions and trade-offs

- **The loop is separate from the UI.** `agent.respond()` takes callbacks to show text and tool calls, so it can be tested with a scripted fake model and reused behind an API later.
- **Guardrail on `read_file`.** It resolves the path (`..`, absolute paths and symlinks) and refuses anything outside the current directory. The tool only accepts `path`: the model's arguments are passed as-is, so exposing the base directory as a parameter would let the model change it.
- **Errors go back to the model as text.** A bad argument becomes a tool result the model can correct, not a crash.
- **History is trimmed on a user message.** Cutting in the middle of a tool round (a tool call without its result) makes the API reject the whole request.
- **History is written atomically** (temp file + rename) and a corrupt file starts a new conversation instead of crashing. The system prompt is always the current one, not the stored one.
- **Configuration fails fast.** `pydantic-settings` validates the environment at startup; the key is a `SecretStr`, so it never shows up in logs or tracebacks.
- **Only complete answers enter the history.** An answer counts as complete when the stream ends with `finish_reason` `stop` or `tool_calls`. Anything else is retried once and then reported, and the whole turn is dropped.

## Lessons learned

The mocked tests passed from day one. These problems only showed up against the real Gemini API, and each one now has a regression test in `tests/test_agent.py` or `tests/test_tools.py`.

| Problem | What happened | Fix |
|---|---|---|
| `thought_signature` | Every tool round failed with `400: Function call is missing a thought_signature`. Gemini attaches a signature to each tool call in a non-standard `extra_content` field and expects it back unchanged. The loop rebuilt tool calls from `id`, `name` and `arguments` only. | Keep `extra_content` (from `model_extra`) and send it back, also in the saved history. |
| `index=None` in parallel tool calls | In streaming, OpenAI numbers tool call pieces and Gemini sends `index=None`. Grouping by `index or 0` merged two parallel calls into one (`read_filecurrent_time`). | Group by `index` when present and by `id` otherwise. |
| Ambiguous date | `current_time` returned `09/12/2026` and the model read it as September 12. | ISO dates: `2026-12-09 18:03 (Wednesday)`. |
| Cut streams | Some streams ended in the middle of a sentence ("...build log tracking the"), and a read timeout half-way crashed the CLI with a traceback. | Check `finish_reason`, catch SDK errors while reading, retry once, never save the partial answer. |

### The file the tool reads can steer the model (indirect prompt injection)

While recording the demo, "Read ../../.env" stopped calling `read_file` after the model had read the repo README. That README contains an example session where the assistant refuses that exact request, and the model copied the refusal instead of calling the tool. Here the effect was harmless, but the mechanism is the one behind indirect prompt injection: text that comes back from a tool ends up in the context with the same weight as the user's instructions. A file, web page or email the agent reads can change what it does next.

That is why the security of `read_file` lives in the guardrail and not in the model. The model can be persuaded, by the user or by whatever it reads. The check in `read_file_inside` runs on every call and does not care what the model was told. The demo asks "Use read_file to open ../../.env" so that the tool call happens and the guardrail is what refuses it.

## Metrics

Streaming latency, 5 real runs per question (December 2026, the main model was often overloaded, so most answers came from a fallback model):

| Question | Tool rounds | Time to first text (median) | Total (median) |
|---|:---:|:---:|:---:|
| "What is 2+2?" | 0 | 1.5 s | 1.5 s |
| "What time is it?" | 1 | 3.0 s | 3.1 s |
| "Summarize README.md in one sentence" | 1 | 3.4 s | 3.5 s |

Each tool round costs one extra model call, which roughly doubles the latency. Token usage and cost are not measured yet.

## What I would improve

- The saved history includes tool results, so the content of every file the assistant reads ends up in plain text in `~/.cli_assistant`. I would store only a short note for `read_file` results, or let the user opt out of saving.
- Summarize old messages instead of dropping them, and measure tokens and cost per question.

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs Python 3.11 for you) and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

1. Clone the repo and create your `.env` at the repo root:

    ```bash
    git clone https://github.com/MarcoLopezP10/applied-ai-engineering.git
    cd applied-ai-engineering
    cp .env.example .env
    ```

2. Open `.env` and paste your key after `GOOGLE_API_KEY=`. Without it, the assistant stops at startup and tells you so.

3. Start the assistant from the repo root, so it can read the repo files (the first run installs the dependencies):

    ```bash
    uv run --project projects/01-cli-ai-assistant assistant chat              # streaming, resumes the conversation
    uv run --project projects/01-cli-ai-assistant assistant chat --reset      # new conversation
    uv run --project projects/01-cli-ai-assistant assistant chat --no-stream  # whole answers
    ```

    Try "What time is it?", "Summarize README.md in 3 points" or "Read ../.env" (it refuses). Type `exit` to quit.

Optional settings, as environment variables or in `.env`: `MODELS='["gemini-flash-lite-latest"]'`, `MAX_HISTORY_MESSAGES=20`, `HISTORY_PATH=/path/to/history.json`.

### Tests and linting

No API key needed: the tests replace the model with a fake one.

```bash
cd projects/01-cli-ai-assistant
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
