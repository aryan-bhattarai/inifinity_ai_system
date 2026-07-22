from functools import lru_cache
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Primary LLM configuration
    PRIMARY_LLM_PROVIDER: str = "groq"
    PRIMARY_LLM_MODEL: str = "llama-3.3-70b-versatile"
    PRIMARY_LLM_API_KEY: str = ""

    # Secondary LLM configuration
    SECONDARY_LLM_PROVIDER: str = "gemini"
    SECONDARY_LLM_MODEL: str = "gemini-2.5-flash"
    SECONDARY_LLM_API_KEY: str = ""

    # Self-hosted LLM server configuration
    SELF_HOSTED_LLM_URL: Optional[str] = "http://localhost:8000/v1"
    SELF_HOSTED_LLM_MODEL: Optional[str] = ""
    SELF_HOSTED_LLM_API_KEY: Optional[str] = ""

    # Telemetry and observability configuration
    LANGCHAIN_TRACING_V2: bool = False
    LANGSCHAIN_API_KEY: str = ""
    LANGCHAIN_PROJECT: str = "production-api"

    # Application environment settings
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    # Rate limiting, caching, and retries
    RATE_LIMIT: str = "20/minute"
    CACHE_TTL_SECONDS: int = 300
    MAX_RETRIES: int = 3

    # Database configuration
    MYSQL_ROOT_PASSWORD: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
