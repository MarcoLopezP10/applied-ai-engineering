"""Settings read from the environment / .env and validated at startup."""

from functools import lru_cache
from pathlib import Path

from dotenv import find_dotenv
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every field can be overridden with an environment variable of the same name
    (case-insensitive), e.g. MODELS='["gemini-flash-lite-latest"]' or MAX_HISTORY_MESSAGES=20."""

    model_config = SettingsConfigDict(extra="ignore")

    # Required. SecretStr hides the value in repr/logs: str(settings) shows '**********'.
    google_api_key: SecretStr
    # Main model first; the rest are fallbacks for when it is overloaded or out of quota
    models: list[str] = ["gemini-3.8-flash", "gemini-flash-lite-latest", "gemini-3-flash-preview"]
    history_path: Path = Path.home() / ".cli_assistant" / "history.json"
    # How many messages (besides the system prompt) are kept and sent to the model
    max_history_messages: int = Field(default=40, ge=2)

    @field_validator("google_api_key")
    @classmethod
    def key_is_not_blank(cls, value: SecretStr) -> SecretStr:
        """`GOOGLE_API_KEY=` (copied from .env.example and not filled in) must fail here,
        with our clear message, not later inside the OpenAI SDK."""
        if not value.get_secret_value().strip():
            raise ValueError("GOOGLE_API_KEY is empty")
        return value


@lru_cache
def get_settings() -> Settings:
    """Load the settings once. Raises pydantic.ValidationError if something is missing.

    The .env is searched from the current directory upwards (the repo root when the
    assistant is launched from there). Real environment variables win over the .env.
    """
    return Settings(_env_file=find_dotenv(usecwd=True) or None)
