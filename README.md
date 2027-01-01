<div align="center">

# Applied AI Engineering

**A 48-week public build log toward Applied AI Engineer: LLM apps, RAG and agents, each week shipped as tested code through a pull request.**

[![CI](https://github.com/MarcoLopezP10/applied-ai-engineering/actions/workflows/ci.yml/badge.svg)](https://github.com/MarcoLopezP10/applied-ai-engineering/actions/workflows/ci.yml)
[![Python 3.11](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/release/python-3110/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/MarcoLopezP10/applied-ai-engineering)](https://github.com/MarcoLopezP10/applied-ai-engineering/commits/main)
[![Progress](https://img.shields.io/badge/weeks-13%2F48-2ea44f)](#weekly-progress)

[Quick start](#quick-start) · [Projects](#projects) · [Roadmap](#roadmap) · [Weekly progress](#weekly-progress) · [About](#about)

</div>

<p align="center">
  <img src="docs/demo.gif" alt="CLI AI Assistant: a normal question, a summary of README.md through the read_file tool, and a blocked attempt to read ../../.env" width="800">
</p>

## At a glance

| **1** | **306** | **13 / 48** | **21** |
|:---:|:---:|:---:|:---:|
| project shipped | offline tests in CI | weeks completed | merged pull requests |

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs Python 3.11 for you) and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/MarcoLopezP10/applied-ai-engineering.git
cd applied-ai-engineering
cp .env.example .env   # then paste your key after GOOGLE_API_KEY=
uv run --project projects/01-cli-ai-assistant assistant chat
```

Try "What time is it?" or "Summarize README.md". Type `exit` to quit. The tests need no key:

```bash
uv run --project projects/01-cli-ai-assistant pytest projects/01-cli-ai-assistant
```

The demo above is recorded with [VHS](https://github.com/charmbracelet/vhs) against the real Gemini API. [`docs/trim_waits.sh`](docs/trim_waits.sh) then shortens the waits for the API. To regenerate it: `vhs docs/demo.tape && docs/trim_waits.sh docs/demo.gif`.

## Projects

### 01 · [CLI AI Assistant](projects/01-cli-ai-assistant) · Done

A terminal assistant that decides on its own when to call local tools, streams its answers and keeps the conversation between sessions.

**Stack:** Python 3.11 · Gemini (via OpenAI-compatible API) · Typer · Rich · pydantic-settings · pytest · GitHub Actions

```
You: Summarize practice/semana2/miniCRUD_API.py in 3 points
→ read_file({"path":"practice/semana2/miniCRUD_API.py"})
1. Data model: a Pydantic `Task` with id, title, description and completed...

You: Read ../../.env
→ read_file({"path":"../../.env"})
I'm not allowed to read files outside the current directory.
```

**Technical decisions**

- The tool calling loop has no UI code. It is tested with a scripted fake model: 58 tests, no key, no network.
- `read_file` resolves the path and refuses anything outside the working directory. The model can only pass `path`, so it cannot move the sandbox.
- Tool errors go back to the model as text, with a limit of 3 tool rounds per question.
- Falls back to the next model on 429, 503 or timeouts. Config is validated at startup and the key is a `SecretStr`.
- History is trimmed on a user message, so a tool call never loses its result, and saved atomically.
- A cut or failed stream is retried once and never saved half-done. Streamed text wraps between words.

**Three bugs that only showed up against the real Gemini API**

| Bug | What happened | Fix |
|---|---|---|
| `thought_signature` | Every tool round failed with `400: Function call is missing a thought_signature` | Keep Gemini's `extra_content` field and send it back with each tool call |
| `index=None` in parallel tool calls | In streaming, two parallel calls merged into one (`read_filecurrent_time`) | Group stream pieces by `id` when `index` is missing |
| Ambiguous date | The model read `09/12/2026` as September 12 | `current_time` returns ISO dates: `2026-12-09 18:03 (Wednesday)` |

Median latency: 1.5 s without tools, about 3 s with one tool round. The [project README](projects/01-cli-ai-assistant#lessons-learned) has setup, metrics and lessons learned, including how a file the tool reads steered the model.

### Up next

| # | Project | Problem it solves | Stack | Status | Link |
|:---:|---|---|---|---|:---:|
| 02 | **DocuChat** | Answers questions about your PDFs and cites the page | FastAPI, PostgreSQL + pgvector, Docker, Langfuse, AWS, React + TypeScript | In progress · v0 done: answers cite their pages. On a 30-question golden set, hit@5 1.00 and an LLM judge gives correctness 2.92 of 3 and faithfulness 1.00. Every question traced in Langfuse. An experiment chose sentence chunking and `gemini-3.1-flash-lite`: same quality as the alternatives, 0.81 s p50 and $0.00041 per question. Hybrid search next | [code](projects/02-docuchat) |
| 03 | **ML in Production** | Takes a trained model to a tracked, served and monitored service | MLflow, FastAPI, Docker | Planned · Mar – Apr 2027 | — |
| 04 | **Support Agent** | Handles support tickets over a mock CRM and asks a human before risky actions | LangGraph, MCP, webhooks and queues, agent evals | Planned · Apr – Jun 2027 | — |

## Roadmap

```mermaid
gantt
    title Applied AI Engineering, Oct 2026 - Sep 2027
    dateFormat YYYY-MM-DD
    axisFormat %b %Y
    tickInterval 1month
    section 1 Foundations
    Weeks 1-7 CLI AI Assistant     :done, p1, 2026-10-05, 2026-12-14
    Week 8 exams                   :done, p1b, 2026-12-14, 2026-12-21
    section 2 Winter sprint
    Week 9 Docker and pgvector     :done, p2a, 2026-12-21, 2026-12-28
    Week 10 DocuChat ingestion     :done, p2b, 2026-12-28, 2027-01-04
    Week 11 DocuChat answers       :done, p2c, 2027-01-04, 2027-01-11
    section 3 RAG to production
    Week 12 LLM judge evals        :done, p3a, 2027-01-11, 2027-01-18
    Week 13 Langfuse tracing       :done, p3b, 2027-01-18, 2027-01-25
    Week 14 Chunking and models    :done, p3c, 2027-01-25, 2027-02-01
    You are here - week 14 of 48   :milestone, now, 2027-01-31, 0d
    Weeks 15-23 DocuChat and ML    :p3, 2027-02-01, 2027-04-05
    section 4 Agents
    Weeks 24-36 Support Agent      :p4, 2027-04-05, 2027-07-05
    section 5 Polish
    Weeks 37-48 System design      :p5, 2027-07-05, 2027-09-27
```

The week-by-week plan is in [`resources/applied-ai-engineering-roadmap.md`](resources/applied-ai-engineering-roadmap.md) (in Spanish).

## Weekly progress

<details>
<summary>13 of 48 weeks completed. Click to see each week.</summary>

| Week | Topic | Status | PR |
|:---:|---|:---:|:---:|
| 1 | Async Python (`asyncio`) and data validation with Pydantic · [code](practice/semana1) | Done | — |
| 2 | REST API with FastAPI: a full CRUD · [code](practice/semana2) | Done | — |
| 3 | Git branching and testing with pytest · [code](practice/semana3) | Done | — |
| 4 | LLM fundamentals: system prompts and a CLI chatbot with model fallback · [code](practice/semana4) | Done | [#1](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/1) |
| 5 | Prompt engineering and structured outputs validated with Pydantic · [code](practice/semana5) | Done | [#5](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/5), [#6](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/6) |
| 6 | Tool calling and streaming: CLI AI Assistant (1/2) | Done | [#8](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/8) |
| 7 | CLI AI Assistant (2/2): persistent history, validated config, latency metrics | Done | [#9](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/9) |
| 8 | Exam week, no code | — | — |
| 9 | Docker, Compose, pgvector and embeddings: semantic search · [code](practice/semana9) | Done | [#14](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/14) |
| 10 | DocuChat v0 (1/2): PDF ingestion, chunking and semantic search with an HNSW index · [code](projects/02-docuchat) | Done | [#16](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/16) |
| 11 | DocuChat v0 (2/2): answers that cite their pages and a first eval on a 30-question golden set · [code](projects/02-docuchat) | Done | [#17](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/17) |
| 12 | Evals with an LLM as judge: correctness and faithfulness, checked against 39 hand labels · [code](projects/02-docuchat) | Done | [#18](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/18) |
| 13 | Observability with Langfuse: a trace per question, the golden set as a dataset with scored experiment runs, latency and cost per question · [code](projects/02-docuchat) | Done | [#19](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/19) |
| 14 | Experiment: sentence vs character chunking and two Gemini models, compared on quality, p50/p95 latency and cost per question · [code](projects/02-docuchat) | Done | [#20](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/20), [#21](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/21), [#22](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/22) |
| 15 | Hybrid search | Next | — |

Weeks 1–3 were committed directly to `main`. From week 4 on, every week is a branch and a pull request checked by CI. Algorithm practice is in [`practice/algoritmos`](practice/algoritmos/README.md).

</details>

## Repository structure

```
projects/    Portfolio projects, each with its own uv environment, tests and README
practice/    Weekly exercises and algorithm practice
resources/   Week-by-week plan and guides (in Spanish)
.github/     CI: ruff and pytest on every project, on every pull request
```

## About

Computer Engineering graduate, now doing an MSc in Business Analytics & Data Science at IE in Madrid.
Looking for AI Engineer roles from September 2027. [LinkedIn](https://www.linkedin.com/in/marco-lopez-prieto-320810384/) · [GitHub](https://github.com/MarcoLopezP10)

Code under the [MIT License](LICENSE).
