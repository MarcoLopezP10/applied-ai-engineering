from pathlib import Path

import pytest
from pydantic import ValidationError

from cli_assistant.config import get_settings


def test_missing_key_fails_at_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY")
    monkeypatch.chdir(tmp_path)  # no .env anywhere above a temp dir
    with pytest.raises(ValidationError, match="google_api_key"):
        get_settings()


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_key_fails_at_load(monkeypatch: pytest.MonkeyPatch, blank: str) -> None:
    """The usual first run: .env copied from .env.example, key not pasted yet."""
    monkeypatch.setenv("GOOGLE_API_KEY", blank)
    with pytest.raises(ValidationError, match="GOOGLE_API_KEY is empty"):
        get_settings()


def test_key_is_hidden_when_printed() -> None:
    settings = get_settings()
    assert "test-key" not in repr(settings) and "test-key" not in str(settings)
    assert settings.google_api_key.get_secret_value() == "test-key"


def test_models_can_be_overridden_with_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODELS", '["model-a", "model-b"]')
    assert get_settings().models == ["model-a", "model-b"]


def test_history_limit_is_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_HISTORY_MESSAGES", "1")
    with pytest.raises(ValidationError, match="max_history_messages"):
        get_settings()


def test_history_path_comes_from_env(isolated_settings: Path) -> None:
    assert get_settings().history_path == isolated_settings
