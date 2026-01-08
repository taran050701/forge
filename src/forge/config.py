from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    service: str = "forge"
    env: str = "dev"
    database_url: str = "postgresql+asyncpg://forge:forge@localhost:5432/forge"
    log_level: str = "INFO"
    lease_ttl_seconds: int = 30
    retry_base_seconds: int = 5
    retry_max_seconds: int = 300

    model_config = {
        "env_prefix": "FORGE_",
        "extra": "ignore",
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()
