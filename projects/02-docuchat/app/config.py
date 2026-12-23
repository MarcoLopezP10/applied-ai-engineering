"""DocuChat settings: one place for everything that can change between environments."""

from functools import lru_cache

from dotenv import find_dotenv
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Size of every embedding. It is a constant, not a setting: it is part of the database
# schema (the `vector(768)` column and its index), so changing it means re-creating the
# table and re-embedding every document. db.py and llm.py both read it from here.
# 768 keeps vectors small and indexable (pgvector's HNSW index takes at most 2000).
EMBEDDING_DIM = 768


class Settings(BaseSettings):
    """Every field can be overridden by an environment variable with the same name
    (case-insensitive), e.g. DATABASE_URL=... or CHUNK_SIZE=800."""

    model_config = SettingsConfigDict(extra="ignore")

    # Required. SecretStr hides the value in repr and logs.
    google_api_key: SecretStr
    database_url: str = "postgresql+psycopg://docuchat:docuchat@localhost:5433/docuchat"
    chat_model: str = "gemini-3.8-flash"  # used from week 11 on, to answer
    # Available until at least May 2028. Do not swap in gemini-embedding-2 without
    # re-embedding everything: its vectors live in a different space.
    embedding_model: str = "gemini-embedding-001"
    embedding_batch_size: int = Field(default=50, ge=1, le=100)  # texts per API call
    chunk_size: int = Field(default=1000, ge=100)  # characters
    chunk_overlap: int = Field(default=150, ge=0)
    max_upload_mb: int = Field(default=20, ge=1)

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


@lru_cache
def get_settings() -> Settings:
    """Load the settings once. Raises pydantic.ValidationError if something is missing.

    The .env is searched from the current directory upwards, so running from the
    project folder finds the one at the repo root. Real environment variables win.
    """
    return Settings(_env_file=find_dotenv(usecwd=True) or None)
