"""DocuChat settings: one place for everything that can change between environments."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Size of every embedding. It is a constant, not a setting: it is part of the database
# schema (the `vector(768)` column and its index), so changing it means re-creating the
# table and re-embedding every document. db.py and llm.py both read it from here.
# 768 keeps vectors small and indexable (pgvector's HNSW index takes at most 2000).
EMBEDDING_DIM = 768


class Settings(BaseSettings):
    """Every field can be overridden by an environment variable with the same name
    (case-insensitive), e.g. DATABASE_URL=... or CHUNK_SIZE=800."""

    # hide_input_in_errors: a validation error must not print the values it got,
    # because one of them is the API key.
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    # Required. SecretStr hides the value in repr and logs.
    google_api_key: SecretStr
    database_url: str = "postgresql+psycopg://docuchat:docuchat@localhost:5433/docuchat"
    # Writes the answers (POST /ask). Chosen with the week 14 experiment (README,
    # Experiments): same quality as gemini-3.5-flash-lite, 4x faster and 20% cheaper.
    # Google retires it on 7 May 2027 at the earliest: rerun run C before then.
    chat_model: str = "gemini-3.1-flash-lite"
    # Another OpenAI-compatible provider for the answers only, e.g. Ollama at
    # http://localhost:11434/v1. Empty: Gemini with GOOGLE_API_KEY. Embeddings and the
    # judge always stay on Gemini, so answers from two providers are graded the same way.
    chat_base_url: str | None = None
    chat_api_key: SecretStr | None = None
    chat_temperature: float = Field(default=0.1, ge=0, le=2)  # low: precision over variety
    # POST /ask waits for the model: each attempt at most 30 s, and no retry starts after
    # 90 s, so the worst case is about 2 minutes (it was 7 with no budget).
    chat_timeout_seconds: float = Field(default=30.0, gt=0)
    chat_budget_seconds: float = Field(default=90.0, gt=0)
    # Grades the eval's answers (evals/judge.py). Keep it fixed: scores from two judges
    # are not comparable, and it should not be the model that wrote the answers. A lite
    # model because the free tier allows only 20 requests a day to the flash models
    # (measured December 2026), and an eval needs about 50 judge calls. It agreed with
    # 39 of 39 hand labels in evals/judge_checks/2026-12-28.json.
    judge_model: str = "gemini-3.5-flash-lite"
    # Available until at least May 2028. Do not swap in gemini-embedding-2 without
    # re-embedding everything: its vectors live in a different space.
    embedding_model: str = "gemini-embedding-001"
    embedding_batch_size: int = Field(default=50, ge=1, le=100)  # texts per API call
    # How ingestion cuts each page (app/ingest.py, split_page). "characters": pieces of
    # chunk_size characters that overlap by chunk_overlap. "sentences": whole sentences
    # up to chunk_size characters, the next chunk repeating the last sentence. Sentences
    # won the week 14 experiment: same quality, 9% fewer prompt tokens. Changing it only
    # affects documents ingested afterwards: stored chunks stay as they were.
    chunk_strategy: Literal["characters", "sentences"] = "sentences"
    chunk_size: int = Field(default=1000, ge=100)  # characters, for both strategies
    chunk_overlap: int = Field(default=150, ge=0)  # characters; "characters" only
    max_upload_mb: int = Field(default=20, ge=1)
    # Tracing with Langfuse (app/tracing.py). Optional: without both keys it is off and
    # nothing leaves this machine. pydantic-settings reads them from the same .env files
    # as the Gemini key, so the SDK does not need its own load_dotenv.
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    # The v5 SDK calls it LANGFUSE_BASE_URL; older guides use LANGFUSE_HOST.
    langfuse_base_url: str = Field(
        default="https://cloud.langfuse.com",  # EU region
        validation_alias=AliasChoices("langfuse_base_url", "langfuse_host"),
    )

    @property
    def chunking(self) -> str:
        """How new documents are chunked, as stored with each one: "sentences/1000" or
        "characters/1000/150". Two documents with different labels were cut differently."""
        if self.chunk_strategy == "sentences":
            return f"sentences/{self.chunk_size}"
        return f"characters/{self.chunk_size}/{self.chunk_overlap}"

    @property
    def tracing_enabled(self) -> bool:
        keys = (self.langfuse_public_key, self.langfuse_secret_key)
        return all(key is not None and key.get_secret_value().strip() for key in keys)

    @field_validator("google_api_key")
    @classmethod
    def key_is_not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("GOOGLE_API_KEY is empty")
        return value

    @model_validator(mode="after")
    def overlap_smaller_than_chunk(self) -> "Settings":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        return self


def env_files(start: Path | None = None) -> tuple[Path, ...]:
    """Every .env from `start` (default: the current directory) up to the filesystem root.

    Farthest first, because pydantic-settings lets later files win: a variable in a
    nearer .env overrides the same variable further up, and a nearer .env without
    the key does not hide the key at the repo root.
    """
    here = (start or Path.cwd()).resolve()
    found = [folder / ".env" for folder in (here, *here.parents) if (folder / ".env").is_file()]
    return tuple(reversed(found))


@lru_cache
def get_settings() -> Settings:
    """Load the settings once. Raises pydantic.ValidationError if something is missing.

    Real environment variables win over every .env file.
    """
    return Settings(_env_file=env_files() or None)
