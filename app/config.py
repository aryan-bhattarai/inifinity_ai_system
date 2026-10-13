from functools import lru_cache
from dotenv import load_dotenv

# Push .env variables into os.environ for external libraries like LangChain
load_dotenv()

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
    PRIMARY_LLM_ENDPOINT: str | None = None

    # Secondary LLM configuration
    SECONDARY_LLM_PROVIDER: str = "gemini"
    SECONDARY_LLM_MODEL: str = "gemini-1.5-pro"
    SECONDARY_LLM_API_KEY: str = ""
    SECONDARY_LLM_ENDPOINT: str | None = None

    # Presenter LLM configuration
    PRESENTER_LLM_PROVIDER: str = "openrouter"
    PRESENTER_LLM_MODEL: str = "gpt-4o-mini"
    PRESENTER_LLM_API_KEY: str = ""

    # Classifier LLM configuration (cheap/fast model for intent classification)
    CLASSIFIER_LLM_PROVIDER: str = "openrouter"
    CLASSIFIER_LLM_MODEL: str = "gpt-4o-mini"
    CLASSIFIER_LLM_API_KEY: str = ""

    # Telemetry and observability configuration
    LANGCHAIN_TRACING_V2: bool = False
    LANGCHAIN_API_KEY: str = ""
    LANGCHAIN_PROJECT: str

    # Security Services
    LLM_GUARD_GRPC_URL: str = "localhost:50051"
    LLM_GUARD_GRPC_TOKEN: str = ""
    LLM_GUARD_GRPC_TIMEOUT: float = 5.0  # Timeout (seconds) for LLM Guard gRPC calls

    # Application environment settings
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    # Rate limiting, caching, and retries
    RATE_LIMIT: str = "20/minute"
    CACHE_TTL_SECONDS: int = 300
    MAX_RETRIES: int = 3
    MAX_TOOL_RETRIES: int = 3
    MAX_TOTAL_TOOL_CALLS: int = 6

    # LLM Latency & Failover Resilience
    PRIMARY_LLM_TIMEOUT: float = 15.0  # Timeout (seconds) for primary LLM calls
    SECONDARY_LLM_TIMEOUT: float = 30.0  # Timeout (seconds) for secondary fallback LLM calls
    LLM_MAX_RETRIES: int = 2  # Internal network retries per provider
    LLM_CIRCUIT_BREAKER_FAILURES: int = 3  # Consecutive failures before opening circuit
    LLM_CIRCUIT_BREAKER_COOLDOWN: float = 60.0  # Cooldown period (seconds) before canary retry

    # Database configuration
    SQL_DIALECT: str = (
        "tsql"  # Dialect to transpile LLM SQL to (e.g. tsql, mysql, postgres)
    )

    # SQL Server Connection Details
    SQL_SERVER: str = "localhost"
    SQL_DB: str = "COPOMIS_TEST"
    SQL_DRIVER: str = "ODBC Driver 18 for SQL Server"

    # Placeholders for explicit credentials (if None, Windows Auth is used)
    SQL_USER: str | None = None
    SQL_PASSWORD: str | None = None

    # Memory and Redis configuration
    REDIS_URL: str = "redis://localhost:6379/0"
    SHORT_TERM_MEMORY_TTL_SECONDS: int = 86400  # Default 24 hours
    SHORT_TERM_MEMORY_WINDOW: int = 2  # Number of recent user queries to retain


@lru_cache
def get_settings() -> Settings:
    return Settings()
