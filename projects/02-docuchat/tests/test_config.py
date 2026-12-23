"""Settings: required key, hidden key, valid chunk sizes."""

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings


def test_defaults() -> None:
    settings = get_settings()
    assert settings.embedding_model == "gemini-embedding-001"
    assert (settings.chunk_size, settings.chunk_overlap) == (1000, 150)
    assert settings.database_url.endswith("@localhost:5433/docuchat")


def test_key_is_hidden_when_printed() -> None:
    settings = get_settings()
    assert "fake-key-for-tests" not in repr(settings)
    assert settings.google_api_key.get_secret_value() == "fake-key-for-tests"


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_key_is_rejected(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", value)
    with pytest.raises(ValidationError, match="GOOGLE_API_KEY is empty"):
        Settings(_env_file=None)


def test_missing_key_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY")
    with pytest.raises(ValidationError, match="google_api_key"):
        Settings(_env_file=None)


def test_overlap_must_be_smaller_than_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHUNK_SIZE", "500")
    monkeypatch.setenv("CHUNK_OVERLAP", "500")
    with pytest.raises(ValidationError, match="CHUNK_OVERLAP must be smaller"):
        Settings(_env_file=None)


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/x")
    monkeypatch.setenv("CHUNK_SIZE", "800")
    settings = Settings(_env_file=None)
    assert settings.database_url == "postgresql+psycopg://u:p@db:5432/x"
    assert settings.chunk_size == 800
