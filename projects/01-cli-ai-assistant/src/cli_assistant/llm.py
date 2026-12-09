"""Gemini client (through the OpenAI SDK) with fallback models."""

from functools import lru_cache
from typing import Any

from openai import APIConnectionError, InternalServerError, OpenAI, RateLimitError

from cli_assistant.config import get_settings

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# Errors worth trying the next model for. APITimeoutError is a subclass of APIConnectionError.
RECOVERABLE_ERRORS = (InternalServerError, RateLimitError, APIConnectionError)


@lru_cache
def get_client() -> OpenAI:
    """Create the client on first use, so importing this module never needs a key."""
    api_key = get_settings().google_api_key.get_secret_value()
    return OpenAI(api_key=api_key, base_url=GEMINI_BASE_URL, max_retries=1, timeout=30)


def complete(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    stream: bool = False,
) -> Any:
    """Call the first available model and return the API response (or stream)."""
    last_error: Exception | None = None
    for model in get_settings().models:
        kwargs: dict[str, Any] = {"model": model, "messages": messages, "stream": stream}
        if tools:
            kwargs["tools"] = tools
        try:
            return get_client().chat.completions.create(**kwargs)
        except RECOVERABLE_ERRORS as error:
            last_error = error
    raise RuntimeError(f"No model is available right now: {last_error}")
