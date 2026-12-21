"""Application settings, loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", frozen=True)

    app_env: Literal["dev", "test", "prod"] = "dev"
    # Defaults match infra/docker-compose.yml for local development only.
    database_url: str = "postgresql+psycopg://needtoknow:needtoknow@localhost:5432/needtoknow"
    redis_url: str = "redis://localhost:6379/0"
    # Seconds to wait on each dependency in the health check.
    health_timeout_s: float = 2.0
    # TODO(phase-2): auth settings (OIDC issuer, audience, JWKS URL).


@lru_cache
def get_settings() -> Settings:
    return Settings()
