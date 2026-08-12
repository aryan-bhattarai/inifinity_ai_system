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
    PRIMARY_LLM_PROVIDER: str = ""
    PRIMARY_LLM_MODEL: str = ""
    PRIMARY_LLM_API_KEY: str = ""
    PRIMARY_LLM_ENDPOINT: Optional[str] = None

    # Secondary LLM configuration
    SECONDARY_LLM_PROVIDER: str = "gemini"
    SECONDARY_LLM_MODEL: str = "gemini-1.5-pro"
    SECONDARY_LLM_API_KEY: str = ""
    SECONDARY_LLM_ENDPOINT: Optional[str] = None
    
    # Presenter LLM configuration
    PRESENTER_LLM_PROVIDER: str = "openai"
    PRESENTER_LLM_MODEL: str = "gpt-4o-mini"
    PRESENTER_LLM_API_KEY: str = ""


    # Telemetry and observability configuration
    LANGCHAIN_TRACING_V2: bool = False
    LANGSCHAIN_API_KEY: str = ""
    LANGCHAIN_PROJECT: str = "production-api"

    # Security Services
    LLM_GUARD_GRPC_URL: str = "localhost:50051"
    LLM_GUARD_GRPC_TOKEN: str = ""

    # Application environment settings
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    # Rate limiting, caching, and retries
    RATE_LIMIT: str = "20/minute"
    CACHE_TTL_SECONDS: int = 300
    MAX_RETRIES: int = 3

    # Database configuration
    SQL_DIALECT: str = "tsql"  # Dialect to transpile LLM SQL to (e.g. tsql, mysql, postgres)
    
    # SQL Server Connection Details
    SQL_SERVER: str = "localhost"
    SQL_DB: str = "LLM_DB"
    SQL_DRIVER: str = "ODBC Driver 18 for SQL Server"
    
    # Placeholders for explicit credentials (if None, Windows Auth is used)
    SQL_USER: Optional[str] = None
    SQL_PASSWORD: Optional[str] = None
    
    # Memory and Redis configuration
    REDIS_URL: str = "redis://localhost:6379/0"
    SHORT_TERM_MEMORY_TTL_SECONDS: int = 86400  # Default 24 hours
    SHORT_TERM_MEMORY_WINDOW: int = 2  # Number of recent user queries to retain

    LLM_GUARD_GRPC_URL: str
    LLM_GUARD_GRPC_TOKEN: str


@lru_cache
def get_settings() -> Settings:
    return Settings()
