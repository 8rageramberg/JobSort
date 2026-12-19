"""Typed settings loaded from the environment and ``.env``.

Why: secrets live only in ``.env``. Errors: ``pydantic.ValidationError`` on bad values.
``ANTHROPIC_API_KEY`` is deliberately not a setting (see CLAUDE.md).
"""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings; env vars use the ``JOBBSORTERER_`` prefix."""

    model_config = SettingsConfigDict(
        env_prefix="JOBBSORTERER_", env_file=".env", extra="ignore", frozen=True
    )

    log_level: str = "INFO"
    db_path: Path = Path("data/jobbsorterer.db")
    nav_token: SecretStr | None = None
    user_email: SecretStr | None = None
    contact: str | None = None
    gmail_app_password: SecretStr | None = None
    max_postings_per_call: int = Field(default=100, gt=0)
    max_chars_per_call: int = Field(default=60_000, gt=0)
