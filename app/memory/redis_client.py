"""Shared Redis client factory and the startup safety check for the Redis settings.

Provides ``get_redis_client`` (one cached ``redis.Redis`` per process, so one connection pool,
with short connect and read timeouts so a slow Redis cannot stall requests for long) and
``validate_redis_settings``. Outside the ``development`` environment the validator refuses to
start the service when ``REDIS_URL`` has no password (``RedisConfigurationError``); a URL that
does not use TLS (``rediss://``) only produces a warning. The URL and password are never
logged. Responses are decoded to ``str``.

Depends on:
    - ``app.config``: ``Settings`` and ``get_settings`` for ``APP_ENV`` and ``REDIS_URL``.
    - ``app.logger.console``: ``ConsoleLogger`` for the TLS warning.
    - ``redis``: the client library.

Used by:
    - ``app.memory.redis_memory``: default client for short-term memory.
    - ``app.api.main``: calls ``validate_redis_settings`` at startup.
    - ``app.auth.factory`` and ``app.auth.throttle``: share the same client.
    - ``tests/test_memory_isolation.py``: covers the validator.

Notes:
    - ``get_redis_client`` is ``lru_cache``-d, so settings changes need a process restart.
"""

from functools import lru_cache
from urllib.parse import urlparse

import redis

from app.config import Settings, get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="Redis_Client")

DEVELOPMENT_ENV = "development"
TLS_SCHEME = "rediss"
SOCKET_TIMEOUT_SECONDS = 2.0


class RedisConfigurationError(Exception):
    """Redis is configured unsafely for this environment; the service must not start."""


def validate_redis_settings(settings: Settings) -> None:
    """Outside development Redis must require a password. Plain redis:// only draws a warning."""
    if settings.APP_ENV.lower() == DEVELOPMENT_ENV:
        return
    parsed = urlparse(settings.REDIS_URL)
    if not parsed.password:
        raise RedisConfigurationError(
            "REDIS_URL must include a password (redis://:password@host:port/db) outside development"
        )
    if parsed.scheme != TLS_SCHEME:
        logger.warning("REDIS_URL does not use TLS (rediss://); data travels unencrypted")


@lru_cache
def get_redis_client() -> redis.Redis:
    """One shared client (and connection pool) for the whole process, with short timeouts."""
    return redis.Redis.from_url(
        get_settings().REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=SOCKET_TIMEOUT_SECONDS,
        socket_timeout=SOCKET_TIMEOUT_SECONDS,
    )
