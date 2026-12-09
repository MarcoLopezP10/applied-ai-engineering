# Applied AI Engineering

**Building, testing and shipping AI systems: LLM applications, RAG, agents and ML in production.**

[![CI](https://github.com/MarcoLopezP10/applied-ai-engineering/actions/workflows/ci.yml/badge.svg)](https://github.com/MarcoLopezP10/applied-ai-engineering/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-E92063?logo=pydantic&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Pytest](https://img.shields.io/badge/Pytest-0A9EDC?logo=pytest&logoColor=white)
![uv](https://img.shields.io/badge/uv-DE5FE9?logo=uv&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini_API-8E75B2?logo=googlegemini&logoColor=white)

My path to **Applied AI Engineer**, from November 2026 to September 2027. I'm Marco López Prieto, a Computer Engineering graduate and MSc student in Business Analytics & Data Science in Madrid. Every week ends with working, tested code merged through a pull request, and every project documents its decisions, metrics and what failed.

---

## Projects

| # | Project | What it does | Stack | Status |
|:---:|---|---|---|:---:|
| 01 | [**CLI AI Assistant**](projects/01-cli-ai-assistant) | Terminal assistant that decides when to use local tools (sandboxed file reading, current time), streams answers and remembers the conversation. 44 offline tests in CI. | Python, OpenAI SDK + Gemini, Typer, Rich, pydantic-settings, pytest, GitHub Actions | Done · demo GIF pending |
| 02 | **DocuChat** | Chat over your PDFs with cited answers, evaluated and observed, deployed on AWS with a web frontend | FastAPI, PostgreSQL + pgvector, Docker, Langfuse, AWS, React + TypeScript | Planned · Dec 2026 – Mar 2027 |
| 03 | **Support Agent** | Customer-support agent over a mock CRM, with memory, human approval and guardrails | LangGraph, MCP, webhooks and queues, agent evals | Planned · Apr – Jun 2027 |
| 04 | **ML in Production** | A model tracked, served behind an API and monitored for drift | MLflow, FastAPI, Docker | Planned · Mar – Apr 2027 |

Each project README covers the problem, architecture, decisions and trade-offs, metrics (quality, cost, latency), what failed and how to run it.

---

## Weekly progress

| Week | Topic | Status | PR |
|:---:|---|:---:|:---:|
| 1 | Asynchronous Python (`asyncio`) and data validation with Pydantic · [code](practice/semana1) | Done | — |
| 2 | REST API design with FastAPI: a full CRUD API · [code](practice/semana2) | Done | — |
| 3 | Git branching and testing with pytest · [code](practice/semana3) | Done | — |
| 4 | LLM fundamentals: system prompts and a CLI chatbot with model fallback · [code](practice/semana4) | Done | [#1](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/1) |
| 5 | Prompt engineering and structured outputs: a code analyzer validated with Pydantic, with retry · [code](practice/semana5) | Done | [#5](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/5), [#6](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/6) |
| 6 | Tool calling and streaming: CLI AI Assistant (1/2) | Done | [#8](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/8) |
| 7 | CLI AI Assistant (2/2): persistent history, validated config, latency metrics | Done | [#9](https://github.com/MarcoLopezP10/applied-ai-engineering/pull/9) |
| 8 | Exam week: minimum mode, review and consolidation | Next | — |
| 9–11 | Docker, pgvector and embeddings: DocuChat v0 | Planned | — |

Weeks 1–3 were committed directly to `main`; from week 4 on, every week is a branch and a pull request checked by CI. Algorithm practice (NeetCode 150) is tracked in [`practice/algoritmos`](practice/algoritmos/README.md).

---

## Roadmap

| Phase | Weeks | Period | Outcome |
|---|:---:|---|---|
| **1. Foundations** | 1–8 | Oct – Dec 2026 | Async Python, FastAPI, testing, LLMs, prompting, tool calling · **CLI AI Assistant** |
| **2. Winter sprint** | 9–11 | Dec 2026 – Jan 2027 | Docker, pgvector, embeddings · **DocuChat v0** |
| **3. RAG to production** | 12–23 | Jan – Apr 2027 | Evals, observability, AWS, CI/CD, React + TypeScript · **DocuChat** with real users · **ML in Production** |
| **4. Agents** | 24–36 | Apr – Jul 2027 | LangGraph, memory, MCP, integrations, guardrails, agent evals · **Support Agent** |
| **5. Polish** | 37–48 | Jul – Sep 2027 | System design and project polish |

The week-by-week plan, with what to build and how, is in [`resources/applied-ai-engineering-roadmap.md`](resources/applied-ai-engineering-roadmap.md) (in Spanish).

---

## Repository structure

```
applied-ai-engineering/
├── projects/    Portfolio projects, each with its own uv environment, tests and README
├── practice/    Weekly exercises (see practice/README.md) and algorithm practice
├── resources/   Week-by-week plan and weekly guides (in Spanish)
└── .github/     CI: ruff and pytest on every project, on every pull request
```

---

## Contact

GitHub: [@MarcoLopezP10](https://github.com/MarcoLopezP10). Feedback on the code is always welcome.
