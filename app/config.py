"""Application settings loaded from environment variables and the ``.env`` file.

Config layer. ``Settings`` is a pydantic-settings model; ``get_settings`` returns one cached
instance for the whole process. ``load_dotenv`` runs first so libraries that read ``os.environ``
directly (LangChain) also see the ``.env`` values. Unknown variables are ignored. Secret values
(API keys, tokens, signing keys, SQL passwords) default to empty or ``None`` and must come from
the environment; they are never logged or hardcoded here. Settings groups:

    - Network hosts registry: named addresses used only by the target presets below.
    - LLM roles (primary, secondary, presenter, classifier): provider, model, API key and
      optional endpoint per role, so providers are replaceable by configuration.
    - Telemetry: LangChain tracing switch, API key and project name (project is required).
    - LLM Guard: target preset, gRPC URL, token, call timeout, certificate path and the
      fail-open switch for an unreachable guard server.
    - Application: environment name, log level, API host and port, worker count, whether the
      interactive docs are exposed, allowed CORS origins.
    - Production start-up rules for these settings live in ``app.startup_checks``.
    - Access tokens: JWT algorithm, signing and verifying keys, issuer, audience, access token
      lifetime and clock leeway (a signing key is required outside development).
    - Refresh tokens and sessions: inactivity lifetime and maximum session length.
    - Login protection: failed attempt limit and lockout duration.
    - Control database: server, database and SQL credentials for clients, users and branch
      rights (login is unavailable until set); plus the client ids served by the data source.
    - Rate limiting, caching and retries: per-user chat rate limit and its on/off switch, cache
      TTL, retry and tool-call caps.
    - LLM resilience: per-provider timeouts, retries and circuit breaker thresholds.
    - Data database: SQL dialect, target preset, server, database name, ODBC driver and optional
      SQL credentials (Windows authentication when none).
    - Conversation log: write-only audit credential, on/off switch and model pricing file.
    - Memory and Redis: Redis URL, short-term memory TTL and window size.

``resolve_network_targets`` fills ``LLM_GUARD_GRPC_URL`` and ``SQL_SERVER`` from the target
presets when they are empty; explicit values always win.

Depends on:
    - ``pydantic`` and ``pydantic_settings``: validation and environment loading.
    - ``python-dotenv``: pushes ``.env`` values into ``os.environ``.

Used by:
    - ``app.api.main``, ``app.auth.*``, ``app.llm.service``, ``app.memory.*``,
      ``app.security.*``, ``app.agent.graph`` and several agent nodes, services,
      repositories, tenancy and usage modules: call ``get_settings`` or take ``Settings``.

Notes:
    - The ``# noqa: E402`` imports must stay after ``load_dotenv()``.
    - ``get_settings`` is cached; tests that change the environment must clear the cache.
"""

from functools import lru_cache

from dotenv import load_dotenv

# Push .env variables into os.environ for external libraries like LangChain
load_dotenv()

from pydantic import model_validator  # noqa: E402  (must follow load_dotenv)
from pydantic_settings import BaseSettings, SettingsConfigDict  # noqa: E402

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
    """Typed application configuration; see the module docstring for the setting groups."""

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

    # Secondary LLM configuration: the fallback when the primary fails or times out. Empty
    # provider or model = no fallback (a warning is logged when a model service is created).
    SECONDARY_LLM_PROVIDER: str = ""
    SECONDARY_LLM_MODEL: str = ""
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
    # Worker processes started by the launch scripts (scripts/launch_main.sh, run_api.*).
    API_WORKERS: int = 1
    # Interactive API docs and the OpenAPI schema. None = on in development, off elsewhere.
    ENABLE_API_DOCS: bool | None = None

    # Browser origins allowed to call the API (comma separated). Empty = none in
    # production; development falls back to any origin. Tokens travel in the
    # Authorization header, so credentialed (cookie) CORS is never enabled.
    CORS_ALLOWED_ORIGINS: str = ""

    # Access tokens. HS* algorithms use JWT_SIGNING_KEY as a shared secret; RS*/ES*
    # use JWT_SIGNING_KEY as the PEM private key and JWT_VERIFYING_KEY as the PEM public key.
    # Outside development the API refuses to start without a signing key.
    JWT_ALGORITHM: str = "HS256"
    JWT_SIGNING_KEY: str = ""
    JWT_VERIFYING_KEY: str = ""
    JWT_ISSUER: str = "infinity-api"
    JWT_AUDIENCE: str = "infinity-chat"
    ACCESS_TOKEN_TTL_SECONDS: int = 900
    JWT_LEEWAY_SECONDS: int = 10

    # Refresh tokens (opaque, stored hashed in Redis, rotated on every use).
    # Each refresh token is valid for REFRESH_TOKEN_TTL_SECONDS of inactivity, and a login
    # session can never be renewed beyond REFRESH_SESSION_MAX_SECONDS from the original login.
    REFRESH_TOKEN_TTL_SECONDS: int = 3600
    REFRESH_SESSION_MAX_SECONDS: int = 43200

    # Login brute-force protection (counted per client + username)
    LOGIN_MAX_FAILED_ATTEMPTS: int = 5
    LOGIN_LOCKOUT_SECONDS: int = 900

    # Control database: clients, users and branch rights. Explicit SQL credentials only.
    # Login is unavailable (HTTP 503) until these are set.
    CONTROL_SQL_SERVER: str = ""  # empty = the same server as SQL_SERVER
    CONTROL_SQL_DB: str = ""
    CONTROL_SQL_USER: str | None = None
    CONTROL_SQL_PASSWORD: str | None = None

    # Clients (comma separated) whose data lives in the single configured SQL Server data
    # source. A token for any other client is refused. Empty = no client is served, so the
    # setting must list the clients that really share this database. (Sessions without a
    # client id, such as the Streamlit demo, are not affected.)
    DATA_SOURCE_CLIENT_IDS: str = ""

    # When the LLM Guard server is unreachable, input and output scans reject the request (False,
    # fail closed). True lets unscanned text through and is meant for local development only.
    LLM_GUARD_FAIL_OPEN: bool = False

    # Longest chat message accepted (characters, after trimming); longer or empty ones get HTTP
    # 422 before the Guard or the model sees them. The Guard models run out of GPU memory on very
    # long texts, and real banking questions are short.
    MAX_CHAT_MESSAGE_CHARS: int = 2000

    # Rate limiting, caching, and retries
    # Per-user limit on chat requests, "<count>/<second|minute|hour>"; enforced in Redis so it is
    # shared by every worker. RATE_LIMIT_ENABLED=false switches it off.
    RATE_LIMIT: str = "20/minute"
    RATE_LIMIT_ENABLED: bool = True
    CACHE_TTL_SECONDS: int = 300
    MAX_RETRIES: int = 3
    MAX_TOOL_RETRIES: int = 3
    MAX_TOTAL_TOOL_CALLS: int = 6
    # Most tool calls actually run for one question; further calls are answered with a refusal note.
    MAX_TOOL_CALLS_PER_TURN: int = 5
    # Size limits for what is sent to the language model (its context window is finite).
    # One tool result keeps at most this many rows / characters; the rest is reported as omitted.
    MAX_TOOL_RESULT_ROWS: int = 30
    MAX_TOOL_RESULT_CHARS: int = 12000
    # Upper bound for all message text in one model call; older tool results are shortened first.
    MAX_PROMPT_CHARS: int = 200000

    # LLM Latency & Failover Resilience
    PRIMARY_LLM_TIMEOUT: float = 15.0  # Timeout (seconds) for primary LLM calls
    # The summary report writes the longest answer, so its primary calls get more time.
    REPORT_LLM_TIMEOUT: float = 45.0
    SECONDARY_LLM_TIMEOUT: float = 30.0  # Timeout (seconds) for secondary fallback LLM calls
    LLM_MAX_RETRIES: int = 2  # Internal network retries per provider
    LLM_CIRCUIT_BREAKER_FAILURES: int = 3  # Consecutive failures before opening circuit
    LLM_CIRCUIT_BREAKER_COOLDOWN: float = 60.0  # Cooldown period (seconds) before canary retry

    # Database configuration
    SQL_DIALECT: str = "tsql"  # Dialect to transpile LLM SQL to (e.g. tsql, mysql, postgres)

    # SQL Server Connection Details
    # Preset selection: 'database_server' | 'tunneled' | 'local' | 'custom'
    DATABASE_TARGET: str = "database_server"
    SQL_SERVER: str = ""
    SQL_DB: str = "INFINITY_120_001"
    SQL_DRIVER: str = "ODBC Driver 18 for SQL Server"
    # Seconds to wait for a database login before giving up. Short, so a missing tunnel or a
    # down server fails requests (and /readyz) in seconds instead of tying workers up for 15+.
    DB_CONNECT_TIMEOUT_SECONDS: int = 5

    # Placeholders for explicit credentials (if None, Windows Auth is used)
    SQL_USER: str | None = None
    SQL_PASSWORD: str | None = None

    # Conversation log (write-only audit credential, INSERT on dbo.conversation_turns only).
    # Persistence is disabled unless both are set; the read credential above is never reused.
    SQL_AUDIT_USER: str | None = None
    SQL_AUDIT_PASSWORD: str | None = None
    CONVERSATION_LOG_ENABLED: bool = True
    MODEL_PRICING_FILE: str = "config/model_pricing.json"  # relative to project root
    # The metric formulas (the one place to edit them); relative to the project root.
    METRIC_DEFINITIONS_FILE: str = "config/metrics.yaml"

    @model_validator(mode="after")
    def resolve_network_targets(self) -> "Settings":
        """Derive the guard URL and SQL server from their target presets when left empty."""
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
    """Return the cached process-wide ``Settings`` instance."""
    return Settings()
