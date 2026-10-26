from functools import lru_cache
from dotenv import load_dotenv

# Push .env variables into os.environ for external libraries like LangChain
load_dotenv()

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# ==============================================================================
# KNOWN NETWORK HOSTS REGISTRY
# ==============================================================================
HOST_MY_LAPTOP = "10.3.4.208"
HOST_OFFICE_LAPTOP = "10.3.5.12"
HOST_GPU_SERVER = "192.168.10.121"
HOST_DATABASE_SERVER = "192.168.50.62"

NETWORK_HOSTS = {
    "my_laptop": HOST_MY_LAPTOP,
    "office_laptop": HOST_OFFICE_LAPTOP,
    "gpu_server": HOST_GPU_SERVER,
    "database_server": HOST_DATABASE_SERVER,
}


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
    # Preset selection: 'gpu_server' | 'office_laptop' | 'tunneled' | 'local' | 'custom'
    LLM_GUARD_TARGET: str = "gpu_server"
    LLM_GUARD_GRPC_URL: str = ""
    LLM_GUARD_GRPC_TOKEN: str = ""
    LLM_GUARD_GRPC_TIMEOUT: float = 5.0  # Timeout (seconds) for LLM Guard gRPC calls
    LLM_GUARD_CERT_PATH: str = "server.crt"

    # Application environment settings
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8090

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
    # Preset selection: 'database_server' | 'tunneled' | 'local' | 'custom'
    DATABASE_TARGET: str = "database_server"
    SQL_SERVER: str = ""
    SQL_DB: str = "INFINITY_120_001"
    SQL_DRIVER: str = "ODBC Driver 18 for SQL Server"

    # Placeholders for explicit credentials (if None, Windows Auth is used)
    SQL_USER: str | None = None
    SQL_PASSWORD: str | None = None

    # Conversation log (write-only audit credential, INSERT on dbo.conversation_turns only).
    # Persistence is disabled unless both are set; the read credential above is never reused.
    SQL_AUDIT_USER: str | None = None
    SQL_AUDIT_PASSWORD: str | None = None
    CONVERSATION_LOG_ENABLED: bool = True
    MODEL_PRICING_FILE: str = "config/model_pricing.json"  # relative to project root

    @model_validator(mode="after")
    def resolve_network_targets(self) -> "Settings":
        # 1. Resolve LLM_GUARD_GRPC_URL from LLM_GUARD_TARGET if not explicitly set
        if not self.LLM_GUARD_GRPC_URL:
            target = (self.LLM_GUARD_TARGET or "gpu_server").strip().lower()
            if target in ("gpu_server", "gpu"):
                self.LLM_GUARD_GRPC_URL = f"{HOST_GPU_SERVER}:50050"
            elif target in ("office_laptop", "office"):
                self.LLM_GUARD_GRPC_URL = f"{HOST_OFFICE_LAPTOP}:50051"
            elif target in ("tunneled", "tunnel", "local", "localhost"):
                self.LLM_GUARD_GRPC_URL = "127.0.0.1:50050"
            elif target in ("my_laptop", "laptop"):
                self.LLM_GUARD_GRPC_URL = f"{HOST_MY_LAPTOP}:50050"
            else:
                self.LLM_GUARD_GRPC_URL = f"{HOST_GPU_SERVER}:50050"

        # 2. Resolve SQL_SERVER from DATABASE_TARGET if not explicitly set
        if not self.SQL_SERVER:
            db_target = (self.DATABASE_TARGET or "database_server").strip().lower()
            if db_target in ("database_server", "database", "db"):
                self.SQL_SERVER = HOST_DATABASE_SERVER
            elif db_target in ("tunneled", "tunnel", "local", "localhost"):
                self.SQL_SERVER = "127.0.0.1"
            elif db_target in ("office_laptop", "office"):
                self.SQL_SERVER = HOST_OFFICE_LAPTOP
            elif db_target in ("my_laptop", "laptop"):
                self.SQL_SERVER = HOST_MY_LAPTOP
            else:
                self.SQL_SERVER = HOST_DATABASE_SERVER

        return self

    # Memory and Redis configuration
    REDIS_URL: str = "redis://localhost:6379/0"
    SHORT_TERM_MEMORY_TTL_SECONDS: int = 86400  # Default 24 hours
    SHORT_TERM_MEMORY_WINDOW: int = 2  # Number of recent user queries to retain


@lru_cache
def get_settings() -> Settings:
    return Settings()
