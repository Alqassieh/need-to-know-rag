"""Application settings, loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url

# Passwords that appear in this repo's defaults and examples. Never valid in prod.
WEAK_DATABASE_PASSWORDS = frozenset(
    {
        "",
        "needtoknow",
        "change-me",
        "changeme",
        "postgres",
        "password",
        "ci-only-not-a-secret",
    }
)


class Settings(BaseSettings):
    # hide_input_in_errors: a validation error must never print DATABASE_URL (password).
    model_config = SettingsConfigDict(extra="ignore", frozen=True, hide_input_in_errors=True)

    app_env: Literal["dev", "test", "prod"] = "dev"
    # Defaults match infra/docker-compose.yml for local development only.
    database_url: str = "postgresql+psycopg://needtoknow:needtoknow@localhost:5432/needtoknow"
    redis_url: str = "redis://localhost:6379/0"
    # Seconds to wait on each dependency in the health check.
    health_timeout_s: float = 2.0

    # --- ingestion ---
    upload_dir: Path = Path("data/uploads")
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    # "fake" is deterministic and downloads nothing: tests and CI use it.
    embedder: Literal["fast", "fake"] = "fast"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    model_cache_dir: Path = Path("data/models")

    # --- development identity (only honoured when app_env is dev or test) ---
    # TODO(phase-2): identity from session; remove these.
    dev_tenant_slug: str = Field(default="dev", pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    dev_user_email: str = "dev@example.test"

    # TODO(phase-2): auth settings (OIDC issuer, audience, JWKS URL).

    @model_validator(mode="after")
    def _refuse_weak_prod_secrets(self) -> "Settings":
        if self.app_env == "prod":
            password = make_url(self.database_url).password or ""
            if password in WEAK_DATABASE_PASSWORDS:
                raise ValueError(
                    "APP_ENV=prod with a default/example database password: "
                    "set a real password in DATABASE_URL"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
