"""Shared fixtures: settings without a real key, a fake embedder, PDFs made on the fly
and a throwaway PostgreSQL database per test.

Tests that need the database skip when it is not reachable. Start it with
`docker compose up -d`. CI runs a pgvector service on the same port and sets
DOCUCHAT_REQUIRE_DB, which turns that skip into a failure.
"""

import io
import os
import uuid
from collections.abc import Iterator, Sequence
from types import SimpleNamespace

import httpx
import numpy as np
import openai
import psycopg
import pytest
from fastapi.testclient import TestClient
from fpdf import FPDF
from psycopg import sql
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app import llm
from app.config import EMBEDDING_DIM, get_settings
from app.db import init_db, make_engine, make_session_factory
from app.main import app, get_chat_model, get_embedder
from app.tracing import disable_tracing

DEFAULT_ADMIN_URL = "postgresql+psycopg://docuchat:docuchat@localhost:5433/docuchat"


@pytest.fixture(autouse=True, scope="session")
def no_tracing() -> None:
    """Tracing off for the whole run, even if a .env has Langfuse keys: tests send nothing."""
    disable_tracing()


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fake key and fresh caches in every test: no test can reach the real Gemini."""
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-key-for-tests")
    get_settings.cache_clear()
    llm.get_client.cache_clear()
    llm.get_chat_client.cache_clear()
    yield
    get_settings.cache_clear()
    llm.get_client.cache_clear()
    llm.get_chat_client.cache_clear()


# ---------------------------------------------------------------- fake embeddings


def topic_vector(text: str, topics: dict[str, int]) -> np.ndarray:
    """Each keyword owns one axis: texts sharing a keyword point the same way."""
    vector = np.full(EMBEDDING_DIM, 0.01, dtype=np.float32)
    for keyword, axis in topics.items():
        if keyword in text.lower():
            vector[axis] += 1.0
    return vector / np.linalg.norm(vector)


class FakeEmbedder:
    """Stands in for app.llm.embed. Records calls; can fail on purpose."""

    def __init__(self, topics: dict[str, int] | None = None, error: Exception | None = None):
        self.topics = topics or {}
        self.error = error
        self.calls: list[list[str]] = []

    def __call__(self, texts: Sequence[str]) -> list[np.ndarray]:
        self.calls.append(list(texts))
        if self.error is not None:
            raise self.error
        return [topic_vector(text, self.topics) for text in texts]


TOPICS = {"transformer": 0, "attention": 0, "paella": 1, "arroz": 1, "docker": 2}


class FakeChat:
    """Stands in for app.llm.chat: returns a scripted answer and records the prompts."""

    def __init__(
        self,
        reply: str = "It is so [1].",
        error: Exception | None = None,
        usage: llm.Usage | None = None,
    ):
        self.reply = reply
        self.error = error
        self.usage = usage or llm.Usage(input_tokens=1000, output_tokens=20)
        self.calls: list[tuple[str, str]] = []

    def __call__(self, system: str, user: str) -> llm.Reply:
        self.calls.append((system, user))
        if self.error is not None:
            raise self.error
        return llm.Reply(text=self.reply, usage=self.usage)


@pytest.fixture
def fake_chat() -> FakeChat:
    return FakeChat()


@pytest.fixture
def fake_embedder() -> FakeEmbedder:
    return FakeEmbedder(TOPICS)


def api_error(
    status: int, headers: dict[str, str] | None = None, body: object = None
) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://example.test/embeddings")
    response = httpx.Response(status, request=request, headers=headers)
    return openai.APIStatusError(f"HTTP {status}", response=response, body=body)


# What Gemini sends when the free-tier daily quota of a model is used up (shortened).
DAILY_QUOTA_BODY = [
    {
        "error": {
            "code": 429,
            "message": "You exceeded your current quota... Quota exceeded for metric: "
            "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20",
            "details": [
                {
                    "violations": [
                        {
                            "quotaMetric": "generate_content_free_tier_requests",
                            "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                        }
                    ]
                }
            ],
        }
    }
]


class FakeOpenAIClient:
    """Same shape as `client.embeddings.create(...)`, scripted errors first."""

    def __init__(self, errors: list[Exception] | None = None, dims: int = EMBEDDING_DIM):
        self.errors = list(errors or [])
        self.dims = dims
        self.calls: list[dict] = []
        self.transform = lambda data: data
        self.embeddings = self

    def create(self, *, model: str, input: list[str], dimensions: int) -> SimpleNamespace:
        self.calls.append({"model": model, "input": list(input), "dimensions": dimensions})
        if self.errors:
            raise self.errors.pop(0)
        data = [
            SimpleNamespace(index=i, embedding=[float(i + 1)] + [0.5] * (self.dims - 1))
            for i in range(len(input))
        ]
        return SimpleNamespace(data=self.transform(data))


# ---------------------------------------------------------------- PDFs


def make_pdf(pages: list[str]) -> bytes:
    """A real PDF with one page per string ('' makes a blank page)."""
    pdf = FPDF()
    pdf.set_font("Helvetica", size=11)
    for text in pages:
        pdf.add_page()
        if text:
            pdf.multi_cell(0, 6, text)
    buffer = io.BytesIO()
    pdf.output(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------- database


def _psycopg_url(url: str) -> str:
    """psycopg wants postgresql://, SQLAlchemy wants postgresql+psycopg://."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


@pytest.fixture
def database_url() -> Iterator[str]:
    """URL of a brand-new database with the schema, dropped after the test."""
    admin_url = os.getenv("TEST_DATABASE_URL", DEFAULT_ADMIN_URL)
    try:
        admin = psycopg.connect(_psycopg_url(admin_url), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        reason = f"PostgreSQL not reachable at {make_url(admin_url).host}: {exc}"
        if os.getenv("DOCUCHAT_REQUIRE_DB"):
            pytest.fail(reason)  # CI sets this: there the database must be up
        pytest.skip(reason)
    name = f"test_docuchat_{uuid.uuid4().hex[:8]}"
    with admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
        engine = make_engine(url)
        try:
            init_db(engine)
            engine.dispose()
            yield url
        finally:
            engine.dispose()
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture
def session(database_url: str) -> Iterator[Session]:
    engine = make_engine(database_url)
    with make_session_factory(engine)() as db_session:
        yield db_session
    engine.dispose()


@pytest.fixture
def client(
    database_url: str,
    fake_embedder: FakeEmbedder,
    fake_chat: FakeChat,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    """The real app (its lifespan included) on the throwaway database, fake Gemini."""
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_settings.cache_clear()
    app.dependency_overrides[get_embedder] = lambda: fake_embedder
    app.dependency_overrides[get_chat_model] = lambda: fake_chat
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
