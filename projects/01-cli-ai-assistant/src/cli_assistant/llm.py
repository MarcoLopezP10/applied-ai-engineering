"""Gemini client (through the OpenAI SDK) with fallback models."""

import os
from functools import lru_cache
from typing import Any

from dotenv import find_dotenv, load_dotenv
from openai import APIConnectionError, InternalServerError, OpenAI, RateLimitError

# Search for .env from the current working directory upwards (the repo root when run from there)
load_dotenv(find_dotenv(usecwd=True))

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# Main model first; the rest are fallbacks for when it is overloaded or out of quota
MODELS = ["gemini-3.8-flash", "gemini-flash-lite-latest", "gemini-3-flash-preview"]
# Errors worth trying the next model for. APITimeoutError is a subclass of APIConnectionError.
RECOVERABLE_ERRORS = (InternalServerError, RateLimitError, APIConnectionError)


class MissingAPIKeyError(RuntimeError):
    """Raised when GOOGLE_API_KEY is not set."""


@lru_cache
def get_client() -> OpenAI:
    """Create the client on first use, so importing this module never needs a key."""
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise MissingAPIKeyError("GOOGLE_API_KEY is not set. Add it to the .env at the repo root.")
    return OpenAI(api_key=api_key, base_url=GEMINI_BASE_URL, max_retries=1, timeout=30)


def complete(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    stream: bool = False,
) -> Any:
    """Call the first available model and return the API response (or stream)."""
    last_error: Exception | None = None
    for model in MODELS:
        kwargs: dict[str, Any] = {"model": model, "messages": messages, "stream": stream}
        if tools:
            kwargs["tools"] = tools
        try:
            return get_client().chat.completions.create(**kwargs)
        except RECOVERABLE_ERRORS as error:
            last_error = error
    raise RuntimeError(f"No model is available right now: {last_error}")
