"""Tracing with Langfuse: every POST /ask becomes a trace with its steps inside.

    answer            (app/generate.py)  the question and the answer
    ├── search        (app/retrieval.py) the chunks found
    │   └── embed     (app/llm.py)       one embedding call per batch
    └── chat          the prompt with the 5 chunks, the answer, tokens and latency

The steps come from @observe(). The model calls come from langfuse.openai, which
records every call of the OpenAI SDK (Gemini's endpoint included) as a generation.

Without both keys, tracing is off: the decorators do nothing and no data leaves this
machine. Tests always run with it off.
"""

from langfuse import Langfuse, get_client

from app.config import Settings


def configure_tracing(settings: Settings) -> bool:
    """Create the process's Langfuse client once. True if traces will be sent.

    Every @observe() and the OpenAI wrapper find this client through get_client().
    """
    if not settings.tracing_enabled:
        disable_tracing()
        return False
    assert settings.langfuse_public_key is not None and settings.langfuse_secret_key is not None
    Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
    )
    return True


def disable_tracing() -> None:
    """A client that sends nothing. Without it, the first @observe() would build a client
    from the environment and warn about the missing key on every call."""
    Langfuse(public_key="tracing-off", secret_key="tracing-off", tracing_enabled=False)


def flush_traces() -> None:
    """Send the traces still in the queue. Call it before the process ends."""
    get_client().flush()
