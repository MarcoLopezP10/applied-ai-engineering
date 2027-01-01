"""Tracing: the shape of an /ask trace, checked offline.

A Langfuse client with an in-memory OpenTelemetry exporter keeps the spans in the
test instead of sending them. The model calls go through the real langfuse.openai
client against a fake HTTP server shaped like Gemini's OpenAI-compatible endpoint.
"""

import json
from collections.abc import Iterator

import httpx
import pytest
from langfuse import Langfuse
from langfuse._client.resource_manager import LangfuseResourceManager
from langfuse.openai import OpenAI
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy.orm import Session

from app import llm
from app.config import Settings
from app.generate import answer
from app.ingest import ingest_pdf
from app.tracing import configure_tracing
from tests.conftest import FakeEmbedder, make_pdf

ANSWER = "The encoder has 6 layers [1]."


def gemini_like(request: httpx.Request) -> httpx.Response:
    """Answers /embeddings and /chat/completions like Gemini's OpenAI endpoint."""
    if request.url.path.endswith("/embeddings"):
        body = json.loads(request.content)
        data = [
            {"object": "embedding", "index": i, "embedding": [0.1] * 768}
            for i in range(len(body["input"]))
        ]
        usage = {"prompt_tokens": 5, "total_tokens": 5}
        return httpx.Response(
            200,
            json={"object": "list", "data": data, "model": body["model"], "usage": usage},
        )
    usage = {"prompt_tokens": 120, "completion_tokens": 9, "total_tokens": 129}
    choice = {
        "index": 0,
        "message": {"role": "assistant", "content": ANSWER},
        "finish_reason": "stop",
    }
    return httpx.Response(
        200,
        json={
            "id": "1",
            "object": "chat.completion",
            "created": 0,
            "model": "gemini-3.1-flash-lite",
            "choices": [choice],
            "usage": usage,
        },
    )


@pytest.fixture
def exporter() -> Iterator[InMemorySpanExporter]:
    """Tracing on for one test, with spans kept in memory. Restores tracing off after."""
    saved = dict(LangfuseResourceManager._instances)
    LangfuseResourceManager._instances.clear()
    memory = InMemorySpanExporter()
    client = Langfuse(
        public_key="pk-test",
        secret_key="sk-test",
        base_url="http://127.0.0.1:9",
        span_exporter=memory,
    )
    yield memory
    client.shutdown()
    LangfuseResourceManager._instances.clear()
    LangfuseResourceManager._instances.update(saved)


@pytest.fixture
def gemini() -> OpenAI:
    transport = httpx.MockTransport(gemini_like)
    return OpenAI(
        api_key="k",
        base_url=llm.GEMINI_BASE_URL,
        http_client=httpx.Client(transport=transport),
        max_retries=0,
    )


def finished(memory: InMemorySpanExporter) -> dict[str, ReadableSpan]:
    from langfuse import get_client

    get_client().flush()
    return {span.name: span for span in memory.get_finished_spans()}


def parent(spans: dict[str, ReadableSpan], name: str) -> str | None:
    by_id = {s.context.span_id: s.name for s in spans.values()}
    span = spans[name]
    return by_id.get(span.parent.span_id) if span.parent else None


def attribute(span: ReadableSpan, key: str):
    return json.loads(span.attributes[f"langfuse.observation.{key}"])


def test_an_answer_is_one_trace_with_its_steps(
    exporter: InMemorySpanExporter, session: Session, gemini: OpenAI
) -> None:
    ingest_pdf(session, "paper.pdf", make_pdf(["The encoder has 6 layers."]), FakeEmbedder())
    result = answer(
        session,
        "How many layers?",
        2,
        lambda texts: llm.embed(texts, client=gemini),
        lambda system, user: llm.chat(system, user, client=gemini),
    )
    assert result.answer == ANSWER

    spans = finished(exporter)
    assert set(spans) == {"answer", "search", "embed", "OpenAI-embedding", "OpenAI-generation"}
    assert parent(spans, "answer") is None  # the root: one trace per question
    assert parent(spans, "search") == "answer"
    assert parent(spans, "embed") == "search"
    assert parent(spans, "OpenAI-embedding") == "embed"
    assert parent(spans, "OpenAI-generation") == "answer"
    # Inputs are the data, not the session or the injected functions.
    assert attribute(spans["answer"], "input") == {"question": "How many layers?", "k": 2}
    assert attribute(spans["search"], "input") == {"query": "How many layers?", "k": 2}
    assert attribute(spans["embed"], "input") == {"texts": 1, "batch_size": 50}


def test_the_model_call_is_a_generation_with_prompt_model_and_tokens(
    exporter: InMemorySpanExporter, gemini: OpenAI
) -> None:
    llm.chat("rules", "the question with chunks", client=gemini)
    generation = finished(exporter)["OpenAI-generation"]
    assert generation.attributes["langfuse.observation.type"] == "generation"
    assert generation.attributes["langfuse.observation.model.name"] == "gemini-3.1-flash-lite"
    assert attribute(generation, "input") == [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "the question with chunks"},
    ]
    usage = attribute(generation, "usage_details")
    assert (usage["prompt_tokens"], usage["completion_tokens"]) == (120, 9)


# ---- configure_tracing


def test_tracing_is_off_without_both_keys() -> None:
    assert configure_tracing(Settings(google_api_key="g")) is False
    only_public = Settings(google_api_key="g", langfuse_public_key="pk-lf-1")
    assert only_public.tracing_enabled is False
    blank = Settings(google_api_key="g", langfuse_public_key=" ", langfuse_secret_key="sk")
    assert blank.tracing_enabled is False


def test_tracing_is_on_with_both_keys(monkeypatch) -> None:
    created = {}

    def fake_langfuse(**kwargs):
        created.update(kwargs)

    monkeypatch.setattr("app.tracing.Langfuse", fake_langfuse)
    settings = Settings(
        google_api_key="g", langfuse_public_key="pk-lf-1", langfuse_secret_key="sk-lf-1"
    )
    assert configure_tracing(settings) is True
    assert created == {
        "public_key": "pk-lf-1",
        "secret_key": "sk-lf-1",
        "base_url": "https://cloud.langfuse.com",
    }


def test_the_old_langfuse_host_name_still_works(monkeypatch) -> None:
    monkeypatch.setenv("LANGFUSE_HOST", "https://us.cloud.langfuse.com")
    assert Settings(google_api_key="g").langfuse_base_url == "https://us.cloud.langfuse.com"


def test_the_keys_do_not_show_in_the_settings_repr() -> None:
    settings = Settings(
        google_api_key="g", langfuse_public_key="pk-lf-1", langfuse_secret_key="sk-lf-secret"
    )
    assert "sk-lf-secret" not in repr(settings)
