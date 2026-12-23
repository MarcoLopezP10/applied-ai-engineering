"""app.llm.embed with a fake OpenAI client: no key, no network."""

from types import SimpleNamespace

import numpy as np
import openai
import pytest
from conftest import FakeOpenAIClient, api_error

from app import llm
from app.config import EMBEDDING_DIM
from app.llm import RETRY_DELAYS_SECONDS, EmbeddingError, embed


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def test_one_unit_vector_per_text() -> None:
    vectors = embed(["a", "b", "c"], client=FakeOpenAIClient(), sleep=Sleeps())
    assert len(vectors) == 3
    for vector in vectors:
        assert vector.shape == (EMBEDDING_DIM,)
        assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-6)


def test_asks_for_the_configured_model_and_size() -> None:
    client = FakeOpenAIClient()
    embed(["a"], client=client)
    assert client.calls == [{"model": "gemini-embedding-001", "input": ["a"], "dimensions": 768}]


def test_sends_texts_in_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "50")
    client = FakeOpenAIClient()
    texts = [f"t{i}" for i in range(120)]
    vectors = embed(texts, client=client)
    assert [len(call["input"]) for call in client.calls] == [50, 50, 20]
    assert [text for call in client.calls for text in call["input"]] == texts
    assert len(vectors) == 120


def test_empty_input_makes_no_call() -> None:
    client = FakeOpenAIClient()
    assert embed([], client=client) == []
    assert client.calls == []


def test_vectors_follow_the_reported_index() -> None:
    client = FakeOpenAIClient()
    client.transform = lambda data: data[::-1]
    first, second = embed(["a", "b"], client=client)
    # The fake puts index + 1 in the first number, so order is visible after normalizing.
    assert first[0] < second[0]


def test_index_none_keeps_the_api_order() -> None:
    client = FakeOpenAIClient()
    client.transform = lambda data: [
        SimpleNamespace(index=None, embedding=d.embedding) for d in data
    ]
    first, second = embed(["a", "b"], client=client)
    assert first[0] < second[0]


def test_missing_vector_is_a_clear_error() -> None:
    client = FakeOpenAIClient()
    client.transform = lambda data: data[:1]
    with pytest.raises(EmbeddingError, match="Asked for 2 embeddings, got 1"):
        embed(["a", "b"], client=client)


def test_wrong_size_is_a_clear_error() -> None:
    with pytest.raises(EmbeddingError, match="has 3072 dimensions, expected 768"):
        embed(["a"], client=FakeOpenAIClient(dims=3072))


@pytest.mark.parametrize("status", [429, 500, 503])
def test_transient_errors_are_retried(status: int) -> None:
    client = FakeOpenAIClient(errors=[api_error(status), api_error(status)])
    sleeps = Sleeps()
    assert len(embed(["a"], client=client, sleep=sleeps)) == 1
    assert sleeps.delays == list(RETRY_DELAYS_SECONDS[:2])


def test_connection_errors_are_retried() -> None:
    request = openai.APIConnectionError(request=api_error(500).request)
    client = FakeOpenAIClient(errors=[request])
    assert len(embed(["a"], client=client, sleep=Sleeps())) == 1


def test_retry_waits_cover_a_rate_limit_minute() -> None:
    assert sum(RETRY_DELAYS_SECONDS) >= 60


def test_gives_up_after_the_last_retry() -> None:
    client = FakeOpenAIClient(errors=[api_error(429)] * (len(RETRY_DELAYS_SECONDS) + 1))
    sleeps = Sleeps()
    with pytest.raises(openai.APIStatusError):
        embed(["a"], client=client, sleep=sleeps)
    assert len(client.calls) == len(RETRY_DELAYS_SECONDS) + 1
    assert sleeps.delays == list(RETRY_DELAYS_SECONDS)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_client_errors_are_not_retried(status: int) -> None:
    client = FakeOpenAIClient(errors=[api_error(status)])
    with pytest.raises(openai.APIStatusError):
        embed(["a"], client=client, sleep=Sleeps())
    assert len(client.calls) == 1


def test_retry_after_header_is_honored_and_capped() -> None:
    client = FakeOpenAIClient(
        errors=[api_error(429, {"retry-after": "7"}), api_error(429, {"retry-after": "900"})]
    )
    sleeps = Sleeps()
    embed(["a"], client=client, sleep=sleeps)
    assert sleeps.delays == [7.0, llm.MAX_RETRY_AFTER_SECONDS]


def test_real_client_has_sdk_retries_off() -> None:
    client = llm.get_client()
    assert client.max_retries == 0
    assert str(client.base_url) == llm.GEMINI_BASE_URL
