"""Settings shared by every service.

Every value has a safe default so the stack boots with `docker compose up`
and no `.env` file. Override anything through environment variables.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-insecure-secret-change-me-before-deploying"


class BaseServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    service_name: str = "aasha"
    environment: str = "development"
    log_level: str = "INFO"
    log_format: str = "text"  # text | json

    database_url: str = "postgresql+asyncpg://aasha:aasha@postgres:5432/aasha"
    db_pool_size: int = 10
    db_max_overflow: int = 10

    # Auth: tokens are issued by user-service and verified locally by every service.
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_ttl_hours: int = 72

    # Internal service URLs (docker network names).
    user_service_url: str = "http://user-service:8000"
    issue_service_url: str = "http://issue-service:8000"
    agent_service_url: str = "http://agent-service:8000"
    analytics_service_url: str = "http://analytics-service:8000"

    cors_origins: str = "*"
    seed_demo_data: bool = True

    @property
    def is_dev(self) -> bool:
        return self.environment.lower() in {"dev", "development", "local", "test"}

    def check_production_safety(self) -> None:
        """Refuse to run outside development with the well-known demo signing key."""
        if not self.is_dev and self.jwt_secret == DEV_JWT_SECRET:
            raise RuntimeError("JWT_SECRET must be set when ENVIRONMENT is not development")


@lru_cache
def get_base_settings() -> BaseServiceSettings:
    return BaseServiceSettings()
