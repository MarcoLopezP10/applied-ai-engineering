"""Gemini through the OpenAI SDK: embeddings, in batches, validated and retried."""

import logging
import time
from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import Any, Protocol

import numpy as np
from openai import APIConnectionError, APIStatusError, OpenAI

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


def _retry_delay(exc: Exception, attempt: int) -> float:
    if isinstance(exc, APIStatusError):
        retry_after = exc.response.headers.get("retry-after")
        try:
            if retry_after is not None:
                return min(max(float(retry_after), 0.0), MAX_RETRY_AFTER_SECONDS)
        except ValueError:
            pass  # an HTTP date instead of seconds: use our schedule
    return RETRY_DELAYS_SECONDS[attempt - 1]


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, APIStatusError):
        return exc.status_code in RETRYABLE_STATUS
    return isinstance(exc, APIConnectionError)  # includes timeouts


def _create_with_retry(
    client: Any, model: str, texts: list[str], sleep: Callable[[float], None]
) -> Any:
    max_attempts = len(RETRY_DELAYS_SECONDS) + 1
    for attempt in range(1, max_attempts + 1):
        try:
            return client.embeddings.create(model=model, input=texts, dimensions=EMBEDDING_DIM)
        except (APIStatusError, APIConnectionError) as exc:
            if not _is_retryable(exc) or attempt == max_attempts:
                raise
            delay = _retry_delay(exc, attempt)
            logger.warning(
                "Embeddings API failed (%s), attempt %s/%s, retrying in %.0f s",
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
    vectors: list[np.ndarray] = []
    for start in range(0, len(texts), size):
        batch = texts[start : start + size]
        response = _create_with_retry(client, settings.embedding_model, batch, sleep)
        vectors.extend(_to_unit_vectors(list(response.data), expected=len(batch)))
    return vectors
