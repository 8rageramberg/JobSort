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
    digest_to: str | None = None  # the only address the digest is ever sent to
    ntfy_topic: SecretStr | None = None  # secret: anyone who knows it can read the pushes
    ntfy_server: str = "https://ntfy.sh"
    ntfy_min_score: int = Field(default=7, ge=1, le=10)
    finn_lookback_days: int = Field(default=2, ge=1, le=7)
    nav_index_lookback_days: int = Field(default=45, ge=1, le=120)
    text_cache_dir: Path = Path("data/cache/text")
    max_postings_per_call: int = Field(default=100, gt=0)
    max_chars_per_call: int = Field(default=60_000, gt=0)
