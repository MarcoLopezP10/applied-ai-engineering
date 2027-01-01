"""Gemini through the OpenAI SDK: embeddings and chat, validated and retried."""

import logging
import re
import time
from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import Any, Protocol, TypeVar

import numpy as np
from langfuse import get_client as get_langfuse
from langfuse import observe

# Same client as openai.OpenAI, and every call it makes is recorded as a generation
# when tracing is on (app/tracing.py). With tracing off it behaves exactly like it.
from langfuse.openai import OpenAI
from openai import APIConnectionError, APIStatusError
from pydantic import BaseModel

from app.config import EMBEDDING_DIM, get_settings

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

RETRYABLE_STATUS = frozenset({429, 500, 503})  # rate limit, transient server errors
# The free tier counts every text: 100 per minute. A big PDF goes over it, and Gemini's
# 429 has no Retry-After header, so the waits add up to just over a minute.
RETRY_DELAYS_SECONDS = (2.0, 4.0, 8.0, 16.0, 32.0)
MAX_RETRY_AFTER_SECONDS = 60.0


class Embedder(Protocol):
    """Anything that turns texts into vectors. The API gets one through a dependency,
    so tests can swap in a fake one."""

    def __call__(self, texts: Sequence[str]) -> list[np.ndarray]: ...


class EmbeddingError(RuntimeError):
    """The embeddings API answered, but not with what we asked for."""


class Usage(BaseModel):
    """Tokens of one chat call, as billed."""

    input_tokens: int
    output_tokens: int  # includes thinking tokens: they are billed as output


class Reply(BaseModel):
    """A chat answer and what it cost in tokens (None if the provider did not say)."""

    text: str
    usage: Usage | None = None


class ChatModel(Protocol):
    """Anything that answers a system + user prompt. Injected like Embedder."""

    def __call__(self, system: str, user: str) -> Reply: ...


class ChatError(RuntimeError):
    """The chat API answered, but with no text or with a cut answer."""


T = TypeVar("T")


@lru_cache
def get_client() -> OpenAI:
    settings = get_settings()
    # max_retries=0: the retry policy is ours (below), not hidden inside the SDK.
    return OpenAI(
        api_key=settings.google_api_key.get_secret_value(),
        base_url=GEMINI_BASE_URL,
        max_retries=0,
        timeout=60.0,
    )


@lru_cache
def get_chat_client() -> OpenAI:
    """The client for the answers: Gemini's (get_client) unless CHAT_BASE_URL points to
    another OpenAI-compatible provider. Embeddings and the judge keep using Gemini."""
    settings = get_settings()
    if not settings.chat_base_url:
        return get_client()
    key = settings.chat_api_key.get_secret_value() if settings.chat_api_key else "none"
    return OpenAI(api_key=key, base_url=settings.chat_base_url, max_retries=0, timeout=60.0)


def usage_of(response: Any) -> Usage | None:
    """Billed tokens of a chat response. Output is total minus input when the total is
    there: Gemma models on the Gemini API leave their thinking out of completion_tokens
    (5 of 702 tokens in one call on 1 Jan 2027) but bill it as output."""
    usage = getattr(response, "usage", None)
    if usage is None or usage.prompt_tokens is None:
        return None
    total = usage.total_tokens
    output = total - usage.prompt_tokens if total else usage.completion_tokens
    if output is None:
        return None  # unknown, not zero: a cost from it would be too low
    return Usage(input_tokens=usage.prompt_tokens, output_tokens=output)


def _retry_delay(exc: Exception, attempt: int) -> float:
    if isinstance(exc, APIStatusError):
        retry_after = exc.response.headers.get("retry-after")
        try:
            if retry_after is not None:
                return min(max(float(retry_after), 0.0), MAX_RETRY_AFTER_SECONDS)
        except ValueError:
            pass  # an HTTP date instead of seconds: use our schedule
    return RETRY_DELAYS_SECONDS[attempt - 1]


def is_daily_quota(exc: Exception) -> bool:
    """A 429 for the per-day quota (free tier: as few as 20 chat requests a day per
    model). Unlike the per-minute limit, waiting a minute does not fix it."""
    if not isinstance(exc, APIStatusError) or exc.status_code != 429:
        return False
    return "PerDay" in f"{exc.body} {exc.message}"


_LIMIT = re.compile(r"limit: (\d+)")


def describe_error(exc: Exception) -> str:
    """One line for logs and eval results. The SDK's message for a 429 is only
    "Error code: 429", so say which quota it was and its limit when the body has it."""
    text = f"{type(exc).__name__}: {exc}"
    if is_daily_quota(exc):
        match = _LIMIT.search(f"{exc.body} {exc.message}")  # type: ignore[attr-defined]
        limit = f", limit {match.group(1)} requests" if match else ""
        text += f" (daily quota used up{limit})"
    return text


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, APIStatusError):
        return exc.status_code in RETRYABLE_STATUS and not is_daily_quota(exc)
    return isinstance(exc, APIConnectionError)  # includes timeouts


def _with_retry(
    call: Callable[[], T],
    what: str,
    sleep: Callable[[float], None],
    *,
    budget_seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> T:
    """Run `call`, retrying transient API errors (429, 5xx, no connection) with backoff.

    With `budget_seconds`, gives up as soon as the next wait would go past it, so a
    caller waiting on an HTTP request gets an error in time instead of minutes later.
    """
    start = clock()
    max_attempts = len(RETRY_DELAYS_SECONDS) + 1
    for attempt in range(1, max_attempts + 1):
        try:
            return call()
        except (APIStatusError, APIConnectionError) as exc:
            if not _is_retryable(exc) or attempt == max_attempts:
                raise
            delay = _retry_delay(exc, attempt)
            if budget_seconds is not None and clock() - start + delay > budget_seconds:
                logger.warning("%s API failed again; out of time budget, giving up", what)
                raise
            logger.warning(
                "%s API failed (%s), attempt %s/%s, retrying in %.0f s",
                what,
                getattr(exc, "status_code", type(exc).__name__),
                attempt,
                max_attempts,
                delay,
            )
            sleep(delay)
    raise AssertionError("unreachable")  # the loop always returns or raises


def _to_unit_vectors(data: list[Any], expected: int) -> list[np.ndarray]:
    if len(data) != expected:
        raise EmbeddingError(f"Asked for {expected} embeddings, got {len(data)}")
    # Gemini sends index=None on some items: keep the API order unless all are set.
    if all(isinstance(item.index, int) for item in data):
        data = sorted(data, key=lambda item: item.index)
    vectors = []
    for position, item in enumerate(data):
        vector = np.asarray(item.embedding, dtype=np.float32)
        if vector.shape != (EMBEDDING_DIM,):
            raise EmbeddingError(
                f"Embedding {position} has {vector.size} dimensions, expected {EMBEDDING_DIM}"
            )
        norm = np.linalg.norm(vector)
        if norm == 0:
            raise EmbeddingError(f"Embedding {position} is all zeros")
        # gemini-embedding-001 only normalizes full-size (3072) vectors.
        vectors.append(vector / norm)
    return vectors


@observe(name="embed", capture_input=False, capture_output=False)  # texts can be a whole PDF
def embed(
    texts: Sequence[str],
    *,
    client: Any = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[np.ndarray]:
    """One unit-length vector of EMBEDDING_DIM numbers per text, in the same order.

    Sends `embedding_batch_size` texts per call. Raises EmbeddingError if a response
    does not match the request, and the SDK's error if the API keeps failing.
    """
    texts = list(texts)
    if not texts:
        return []
    settings = get_settings()
    client = client or get_client()
    size = settings.embedding_batch_size
    get_langfuse().update_current_span(
        input={"texts": len(texts), "batch_size": size},
        metadata={"model": settings.embedding_model},
    )
    vectors: list[np.ndarray] = []
    for start in range(0, len(texts), size):
        batch = texts[start : start + size]
        response = _with_retry(
            lambda batch=batch: client.embeddings.create(
                model=settings.embedding_model, input=batch, dimensions=EMBEDDING_DIM
            ),
            "Embeddings",
            sleep,
        )
        vectors.extend(_to_unit_vectors(list(response.data), expected=len(batch)))
    return vectors


def _complete(
    messages: list[dict[str, str]],
    *,
    model: str,
    temperature: float,
    what: str,
    client: Any,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    json_mode: bool = False,
) -> Reply:
    """One chat completion with the shared retries, timeout and time budget.

    Raises ChatError if the answer is empty or was cut (finish_reason other than
    "stop"): half an answer is worse than an error.
    """
    settings = get_settings()
    kwargs: dict[str, Any] = {
        "model": model,
        "temperature": temperature,
        "messages": messages,
        "timeout": settings.chat_timeout_seconds,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    response = _with_retry(
        lambda: client.chat.completions.create(**kwargs),
        what,
        sleep,
        budget_seconds=settings.chat_budget_seconds,
        clock=clock,
    )
    if not response.choices:
        raise ChatError(f"The {what.lower()} API returned no choices")
    choice = response.choices[0]
    text = (choice.message.content or "").strip()
    if not text:
        raise ChatError(f"The {what.lower()} API returned an empty answer")
    if choice.finish_reason != "stop":
        raise ChatError(f"The answer was cut (finish_reason={choice.finish_reason})")
    return Reply(text=text, usage=usage_of(response))


def chat(
    system: str,
    user: str,
    *,
    client: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Reply:
    """The model's answer to one system + user prompt, stripped, and its tokens.

    Uses one fixed model (no fallbacks), so eval numbers stay comparable, through
    get_chat_client (Gemini unless CHAT_BASE_URL says otherwise). Each attempt waits at
    most `chat_timeout_seconds`, and no retry starts after `chat_budget_seconds`:
    someone is waiting on the other side of POST /ask. Raises ChatError if the answer
    is empty or was cut.
    """
    settings = get_settings()
    return _complete(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        model=settings.chat_model,
        temperature=settings.chat_temperature,
        what="Chat",
        client=client or get_chat_client(),
        sleep=sleep,
        clock=clock,
    )


def chat_json(
    messages: list[dict[str, str]],
    *,
    model: str,
    client: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """A JSON answer from `model` at temperature 0, for the eval's judge.

    JSON mode makes the model return a JSON object; it does not check its fields.
    The caller validates them (evals/judge.py). Same retries and budget as chat().
    """
    return _complete(
        messages,
        model=model,
        temperature=0.0,
        what="Judge",
        client=client or get_client(),  # always Gemini: the judge must not change
        sleep=sleep,
        clock=clock,
        json_mode=True,
    ).text
