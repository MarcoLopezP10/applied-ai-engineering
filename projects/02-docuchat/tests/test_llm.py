"""app.llm.embed and app.llm.chat with fake OpenAI clients: no key, no network."""

import re
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import openai
import pytest
from conftest import DAILY_QUOTA_BODY, FakeOpenAIClient, api_error

from app import llm
from app.config import EMBEDDING_DIM
from app.llm import (
    RETRY_DELAYS_SECONDS,
    ChatError,
    EmbeddingError,
    Usage,
    chat,
    chat_json,
    embed,
    usage_of,
)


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


# ---- chat


class FakeChatClient:
    """Same shape as `client.chat.completions.create(...)`, scripted errors first."""

    def __init__(
        self,
        content: str | None = "  An answer [1].  ",
        finish_reason: str = "stop",
        errors: list[Exception] | None = None,
        no_choices: bool = False,
        usage: SimpleNamespace | None = None,
    ):
        self.usage = usage
        self.content = content
        self.finish_reason = finish_reason
        self.errors = list(errors or [])
        self.no_choices = no_choices
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs) -> SimpleNamespace:
        self.calls.append(kwargs)
        if self.errors:
            raise self.errors.pop(0)
        if self.no_choices:
            return SimpleNamespace(choices=[])
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason=self.finish_reason)],
            usage=self.usage,
        )


def tokens(prompt: int | None, completion: int | None, total: int | None) -> SimpleNamespace:
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)


def test_chat_returns_the_stripped_answer_of_the_configured_model() -> None:
    client = FakeChatClient(usage=tokens(1200, 30, 1230))
    reply = chat("system rules", "the question", client=client)
    assert reply.text == "An answer [1]."
    assert reply.usage == Usage(input_tokens=1200, output_tokens=30)
    assert client.calls == [
        {
            "model": "gemini-3.1-flash-lite",
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": "system rules"},
                {"role": "user", "content": "the question"},
            ],
            "timeout": 30.0,
        }
    ]


@pytest.mark.parametrize(
    ("client", "message"),
    [
        (FakeChatClient(content=None), "empty answer"),
        (FakeChatClient(content="   "), "empty answer"),
        (FakeChatClient(finish_reason="length"), "cut (finish_reason=length)"),
        (FakeChatClient(no_choices=True), "no choices"),
    ],
)
def test_chat_rejects_empty_or_cut_answers(client: FakeChatClient, message: str) -> None:
    with pytest.raises(ChatError, match=re.escape(message)):
        chat("s", "u", client=client)


def test_chat_retries_transient_errors() -> None:
    client = FakeChatClient(errors=[api_error(503), api_error(429)])
    sleeps = Sleeps()
    assert chat("s", "u", client=client, sleep=sleeps).text == "An answer [1]."
    assert sleeps.delays == list(RETRY_DELAYS_SECONDS[:2])


def test_chat_does_not_retry_a_bad_request() -> None:
    client = FakeChatClient(errors=[api_error(400)])
    with pytest.raises(openai.APIStatusError):
        chat("s", "u", client=client, sleep=Sleeps())
    assert len(client.calls) == 1


class SlowClock:
    """A fake clock: sleeping and every API call move it forward."""

    def __init__(self, seconds_per_call: float):
        self.now = 0.0
        self.seconds_per_call = seconds_per_call
        self.delays: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)
        self.now += seconds


def test_chat_gives_up_when_the_time_budget_runs_out() -> None:
    # Every call times out after 30 s. Budget 90 s: calls end at 30, 62 and 96 s, and
    # waiting 8 s more would pass 90, so the third failure is the last one.
    clock = SlowClock(seconds_per_call=30.0)
    timeout = openai.APITimeoutError(request=api_error(500).request)
    client = FakeChatClient(errors=[timeout] * 6)
    original_create = client.create

    def slow_create(**kwargs):
        clock.now += clock.seconds_per_call
        return original_create(**kwargs)

    client.create = slow_create
    with pytest.raises(openai.APITimeoutError):
        chat("s", "u", client=client, sleep=clock.sleep, clock=clock)
    assert len(client.calls) == 3
    assert clock.delays == [2.0, 4.0]
    assert clock.now <= 96.0


def test_embeddings_have_no_time_budget() -> None:
    # Uploads wait for the per-minute quota: all retries are used.
    client = FakeOpenAIClient(errors=[api_error(429)] * len(RETRY_DELAYS_SECONDS))
    sleeps = Sleeps()
    assert len(embed(["a"], client=client, sleep=sleeps)) == 1
    assert sleeps.delays == list(RETRY_DELAYS_SECONDS)


def test_daily_quota_is_not_retried() -> None:
    # Found in the real eval: 20 requests a day per model. Waiting a minute is useless.
    client = FakeChatClient(errors=[api_error(429, body=DAILY_QUOTA_BODY)])
    sleeps = Sleeps()
    with pytest.raises(openai.APIStatusError):
        chat("s", "u", client=client, sleep=sleeps)
    assert len(client.calls) == 1
    assert sleeps.delays == []


def test_describe_error_says_which_quota_and_its_limit() -> None:
    # The SDK's own text for a 429 is only "Error code: 429" (seen in the real check).
    daily = api_error(429, body=DAILY_QUOTA_BODY)
    assert llm.describe_error(daily) == (
        "APIStatusError: HTTP 429 (daily quota used up, limit 20 requests)"
    )
    assert llm.describe_error(api_error(503)) == "APIStatusError: HTTP 503"
    assert llm.describe_error(ChatError("cut")) == "ChatError: cut"


def test_per_minute_429_is_still_retried() -> None:
    assert not llm.is_daily_quota(api_error(429))
    assert llm.is_daily_quota(api_error(429, body=DAILY_QUOTA_BODY))
    assert not llm.is_daily_quota(api_error(503, body=DAILY_QUOTA_BODY))


# ---- tokens and the chat provider


def test_output_tokens_include_thinking() -> None:
    # A real Gemma call: completion_tokens=5 but total_tokens=702 for a prompt of 8.
    assert usage_of(SimpleNamespace(usage=tokens(8, 5, 702))) == Usage(
        input_tokens=8, output_tokens=694
    )


def test_output_tokens_fall_back_to_completion_without_a_total() -> None:
    assert usage_of(SimpleNamespace(usage=tokens(8, 5, None))) == Usage(
        input_tokens=8, output_tokens=5
    )


@pytest.mark.parametrize("usage", [None, tokens(None, None, None), tokens(8, None, None)])
def test_no_usage_gives_none(usage: SimpleNamespace | None) -> None:
    assert usage_of(SimpleNamespace(usage=usage)) is None
    assert chat("s", "u", client=FakeChatClient(usage=usage)).usage is None


def test_chat_client_is_gemini_by_default() -> None:
    assert llm.get_chat_client() is llm.get_client()


def test_chat_client_follows_chat_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAT_BASE_URL", "http://localhost:11434/v1/")
    monkeypatch.setenv("CHAT_API_KEY", "ollama")
    client = llm.get_chat_client()
    assert str(client.base_url) == "http://localhost:11434/v1/"
    assert client.api_key == "ollama"
    assert client.max_retries == 0
    assert str(llm.get_client().base_url) == llm.GEMINI_BASE_URL  # embeddings stay


def test_chat_uses_the_chat_client_and_the_judge_gemini() -> None:
    gemini, other = FakeChatClient(content="{}"), FakeChatClient()
    # patch, not monkeypatch: undone here, before conftest clears the real caches
    with (
        patch.object(llm, "get_client", return_value=gemini),
        patch.object(llm, "get_chat_client", return_value=other),
    ):
        chat("s", "u")
        chat_json([{"role": "user", "content": "grade"}], model="judge")
    assert len(other.calls) == 1
    assert [call["model"] for call in gemini.calls] == ["judge"]
