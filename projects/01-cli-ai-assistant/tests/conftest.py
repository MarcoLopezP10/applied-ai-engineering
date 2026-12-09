"""Shared fixtures: every test runs with a fake key and a temporary history file."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from cli_assistant.config import get_settings
from cli_assistant.llm import get_client


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Real environment variables win over any .env, so the real key is never used here."""
    history_file = tmp_path / "history.json"
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setenv("HISTORY_PATH", str(history_file))
    monkeypatch.delenv("MODELS", raising=False)
    monkeypatch.delenv("MAX_HISTORY_MESSAGES", raising=False)
    get_settings.cache_clear()
    get_client.cache_clear()
    yield history_file
    get_settings.cache_clear()
    get_client.cache_clear()
