"""Unit tests for embeddings_demo with a fake Gemini client: no key, no network, no database."""

from types import SimpleNamespace

import embeddings_demo
import numpy as np
import openai
import pytest
from embeddings_demo import (
    DIMENSIONES,
    EMBEDDING_MODEL,
    MAX_ATTEMPTS,
    EmbeddingError,
    embed,
)
from fakes import FakeClient, api_error, topic_vectorizer


def no_sleep(seconds: float) -> None:
    pass


class SleepRecorder:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def test_one_unit_vector_of_768_per_text() -> None:
    client = FakeClient(topic_vectorizer({"perro": 0, "gato": 1}))
    vectors = embed(["un perro", "un gato", "nada"], client)

    assert len(vectors) == 3
    for vector in vectors:
        assert vector.shape == (DIMENSIONES,)
        assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-6)


def test_asks_for_the_right_model_and_size_in_one_call() -> None:
    client = FakeClient()
    embed(["a", "b"], client)
    assert client.calls == [
        {"model": EMBEDDING_MODEL, "input": ["a", "b"], "dimensions": 768}
    ]


def test_vectors_follow_the_index_the_api_reports() -> None:
    client = FakeClient(
        topic_vectorizer({"perro": 0, "gato": 1}), transform=lambda data: data[::-1]
    )
    perro, gato = embed(["perro", "gato"], client)
    assert perro.argmax() == 0
    assert gato.argmax() == 1


def test_empty_input_makes_no_call() -> None:
    client = FakeClient()
    assert embed([], client) == []
    assert client.calls == []


def test_fewer_vectors_than_texts_is_a_clear_error() -> None:
    client = FakeClient(transform=lambda data: data[:1])
    with pytest.raises(EmbeddingError, match="Asked for 2 embeddings, got 1"):
        embed(["a", "b"], client)


def test_wrong_dimension_is_a_clear_error() -> None:
    client = FakeClient(vectorize=lambda text: [0.1] * 3072)
    with pytest.raises(EmbeddingError, match="has 3072 dimensions, expected 768"):
        embed(["a"], client)


def test_all_zero_vector_is_rejected() -> None:
    client = FakeClient(vectorize=lambda text: [0.0] * DIMENSIONES)
    with pytest.raises(EmbeddingError, match="all zeros"):
        embed(["a"], client)


def test_index_none_keeps_api_order() -> None:
    def drop_index(data: list) -> list:
        return [SimpleNamespace(index=None, embedding=d.embedding) for d in data]

    client = FakeClient(topic_vectorizer({"perro": 0, "gato": 1}), transform=drop_index)
    perro, gato = embed(["perro", "gato"], client)
    assert (perro.argmax(), gato.argmax()) == (0, 1)


@pytest.mark.parametrize("status", [429, 503])
def test_retries_rate_limit_and_overload_with_backoff(status: int) -> None:
    client = FakeClient(errors=[api_error(status), api_error(status)])
    sleep = SleepRecorder()

    vectors = embed(["a"], client, sleep=sleep)

    assert len(vectors) == 1
    assert len(client.calls) == 3
    assert sleep.delays == [1.0, 2.0]


def test_gives_up_after_max_attempts() -> None:
    client = FakeClient(errors=[api_error(503)] * MAX_ATTEMPTS)
    sleep = SleepRecorder()

    with pytest.raises(openai.APIStatusError) as info:
        embed(["a"], client, sleep=sleep)

    assert info.value.status_code == 503
    assert len(client.calls) == MAX_ATTEMPTS
    assert sleep.delays == [1.0, 2.0, 4.0]


@pytest.mark.parametrize("status", [400, 401, 404, 500])
def test_other_errors_are_not_retried(status: int) -> None:
    client = FakeClient(errors=[api_error(status)])
    with pytest.raises(openai.APIStatusError):
        embed(["a"], client, sleep=no_sleep)
    assert len(client.calls) == 1


def test_missing_api_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # An empty value is "set", so load_dotenv will not overwrite it from the real .env.
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    with pytest.raises(EmbeddingError, match="GOOGLE_API_KEY is missing"):
        embeddings_demo.get_client()


def test_client_disables_sdk_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-key-for-tests")
    client = embeddings_demo.get_client()
    assert client.max_retries == 0
    assert str(client.base_url) == embeddings_demo.GEMINI_BASE_URL


def test_database_url_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert embeddings_demo.database_url() == embeddings_demo.DEFAULT_DATABASE_URL
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@elsewhere:6543/db")
    assert embeddings_demo.database_url() == "postgresql://u:p@elsewhere:6543/db"


def test_buscar_rejects_k_below_one() -> None:
    with pytest.raises(ValueError, match="k must be at least 1"):
        embeddings_demo.buscar(conn=None, pregunta="hola", k=0, client=FakeClient())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [("7", 7.0), ("600", embeddings_demo.MAX_RETRY_AFTER_SECONDS), ("soon", 1.0)],
)
def test_429_waits_what_retry_after_says_capped(
    retry_after: str, expected: float
) -> None:
    client = FakeClient(errors=[api_error(429, {"retry-after": retry_after})])
    sleep = SleepRecorder()
    embed(["a"], client, sleep=sleep)
    assert sleep.delays == [expected]
