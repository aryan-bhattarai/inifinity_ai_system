"""Builds and caches the authentication services from settings.

Layer: auth, composition root. ``create_control_engine`` builds the read-only SQLAlchemy engine
for the control database from the four ``CONTROL_SQL_*`` settings; if any is missing it returns
None and never falls back to the data engine's identity (least privilege).
``create_user_directory`` returns the SQL Server directory, or ``UnconfiguredUserDirectory``
(every lookup fails, login returns 503) when no control database is configured.
``get_token_service`` validates the JWT settings once and caches the service.
``validate_session_settings`` requires positive refresh lifetimes and a session limit that is
not shorter than one refresh token. ``get_branch_catalog`` reads open branches from the data
database; ``get_session_store`` is the Redis refresh-token store, also used per request to see
whether a login session was revoked. ``get_auth_service`` wires directory, branch catalog,
scrypt hasher, token service, Redis throttle and refresh service into one cached ``AuthService``.

Depends on:
    - ``app.auth.*``: all auth components that are wired together here.
    - ``app.config``: ``Settings`` and ``get_settings``.
    - ``app.logger.console``: warning when the control database is not configured.
    - ``app.memory.redis_client``: shared Redis client for sessions and throttle.
    - ``app.services.database_service``: ``build_connection_url`` for the control engine and
      ``DatabaseService`` for the data engine of the branch catalog.
    - ``sqlalchemy``: engine creation.

Used by:
    - ``app.api.main``: ``get_token_service`` at import (fail fast on unsafe JWT settings),
      ``get_auth_service`` as a route dependency.
    - ``app.api.auth``: ``get_token_service`` and ``get_session_store`` as dependencies.
    - ``tests.test_auth_api``: overrides or clears the cached services.

Notes:
    - ``get_auth_service`` is created lazily on the first login or refresh, so invalid session
      settings surface at that moment rather than at startup.
    - The control engine credentials come from settings only and are never logged.
"""

from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.auth.branch_catalog import BranchCatalog, SqlServerBranchCatalog
from app.auth.directory import UserDirectory
from app.auth.errors import AuthConfigurationError
from app.auth.login_service import AuthService
from app.auth.password import ScryptPasswordHasher
from app.auth.refresh_service import RefreshService
from app.auth.refresh_store import RedisRefreshTokenStore, RefreshTokenStore
from app.auth.sqlserver_directory import SqlServerUserDirectory, UnconfiguredUserDirectory
from app.auth.throttle import RedisLoginThrottle
from app.auth.token_service import TokenService, build_token_settings
from app.config import Settings, get_settings
from app.logger.console import ConsoleLogger
from app.memory.redis_client import get_redis_client
from app.services.database_service import DatabaseService, build_connection_url

logger = ConsoleLogger(name="Auth_Factory")


def create_control_engine(settings: Settings) -> Engine | None:
    """Builds the read-only engine for the control database, or None when it is not configured.

    Explicit SQL credentials are required; it never falls back to the data engine's identity.
    An empty ``CONTROL_SQL_SERVER`` means the control database is on the same server as the data
    (``SQL_SERVER``), which keeps it correct when ``DATABASE_TARGET`` switches host.
    """
    if not (
        settings.CONTROL_SQL_DB and settings.CONTROL_SQL_USER and settings.CONTROL_SQL_PASSWORD
    ):
        return None
    auth = f"UID={settings.CONTROL_SQL_USER};PWD={settings.CONTROL_SQL_PASSWORD}"
    server = settings.CONTROL_SQL_SERVER or settings.SQL_SERVER
    url = build_connection_url(server, settings.CONTROL_SQL_DB, settings.SQL_DRIVER, auth)
    return create_engine(
        url, pool_pre_ping=True, connect_args={"timeout": settings.DB_CONNECT_TIMEOUT_SECONDS}
    )


def create_user_directory(settings: Settings) -> UserDirectory:
    """Returns the SQL Server directory for the control database.

    When the control database is not configured it returns a directory whose lookups all fail.
    """
    engine = create_control_engine(settings)
    if engine is None:
        logger.warning("Control database is not configured: login is unavailable")
        return UnconfiguredUserDirectory()
    return SqlServerUserDirectory(engine)


@lru_cache
def get_token_service() -> TokenService:
    """The process-wide token service; raises ``AuthConfigurationError`` on unsafe JWT settings."""
    return TokenService(build_token_settings(get_settings()))


def validate_session_settings(settings: Settings) -> None:
    """Refresh-token lifetimes must be positive and a session must outlast one refresh token."""
    if settings.REFRESH_TOKEN_TTL_SECONDS <= 0 or settings.REFRESH_SESSION_MAX_SECONDS <= 0:
        raise AuthConfigurationError("Refresh token lifetimes must be positive")
    if settings.REFRESH_SESSION_MAX_SECONDS < settings.REFRESH_TOKEN_TTL_SECONDS:
        raise AuthConfigurationError(
            "REFRESH_SESSION_MAX_SECONDS must not be shorter than REFRESH_TOKEN_TTL_SECONDS"
        )


@lru_cache
def get_user_directory() -> UserDirectory:
    """The process-wide user directory (one control-database engine and pool)."""
    return create_user_directory(get_settings())


@lru_cache
def get_branch_catalog() -> BranchCatalog:
    """The process-wide branch catalog, on the (read-only) data database engine."""
    return SqlServerBranchCatalog(DatabaseService().engine)


@lru_cache
def get_session_store() -> RefreshTokenStore:
    """The process-wide refresh-token store; also answers whether a login session was revoked."""
    return RedisRefreshTokenStore(get_redis_client(), get_settings().REFRESH_SESSION_MAX_SECONDS)


@lru_cache
def get_auth_service() -> AuthService:
    """The process-wide ``AuthService`` wired from settings. Validates the session lifetimes first."""
    settings = get_settings()
    validate_session_settings(settings)
    directory = get_user_directory()
    branches = get_branch_catalog()
    tokens = get_token_service()
    sessions = RefreshService(
        directory=directory,
        branches=branches,
        tokens=tokens,
        store=get_session_store(),
        token_ttl_seconds=settings.REFRESH_TOKEN_TTL_SECONDS,
        session_max_seconds=settings.REFRESH_SESSION_MAX_SECONDS,
    )
    return AuthService(
        directory=directory,
        branches=branches,
        hasher=ScryptPasswordHasher(),
        tokens=tokens,
        throttle=RedisLoginThrottle.from_settings(settings),
        sessions=sessions,
    )
