"""Settings: required key, hidden key, valid chunk sizes."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings, env_files, get_settings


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


def test_validation_errors_do_not_print_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "AIza-very-secret")
    monkeypatch.setenv("CHUNK_OVERLAP", "5000")
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert "AIza-very-secret" not in str(error.value)


def test_env_files_are_found_upwards_farthest_first(tmp_path: Path) -> None:
    project = tmp_path / "projects" / "docuchat"
    project.mkdir(parents=True)
    (tmp_path / ".env").write_text("A=1\n")
    (tmp_path / "projects" / ".env").write_text("B=2\n")
    found = env_files(project)
    assert found[-2:] == (tmp_path / ".env", tmp_path / "projects" / ".env")


def test_nearer_env_without_the_key_does_not_hide_the_root_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The repo has a projects/.env with other variables and the key at the root.
    monkeypatch.delenv("GOOGLE_API_KEY")
    project = tmp_path / "projects" / "docuchat"
    project.mkdir(parents=True)
    (tmp_path / ".env").write_text("GOOGLE_API_KEY=root-key\nCHUNK_SIZE=900\n")
    (tmp_path / "projects" / ".env").write_text("POSTGRES_USER=someone\nCHUNK_SIZE=800\n")
    monkeypatch.chdir(project)
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.google_api_key.get_secret_value() == "root-key"
    assert settings.chunk_size == 800  # the nearer file wins


def test_chunking_label_says_how_documents_are_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_settings().chunking == "sentences/1000"
    monkeypatch.setenv("CHUNK_STRATEGY", "characters")
    monkeypatch.setenv("CHUNK_OVERLAP", "100")
    assert Settings(_env_file=None).chunking == "characters/1000/100"
