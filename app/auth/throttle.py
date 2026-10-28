"""Login throttling: lock a client and username after repeated failed logins.

Layer: auth. ``LoginThrottle`` is the interface the login service uses; ``RedisLoginThrottle``
counts failures under ``auth:login_failures:<key>`` (the key is the lowercased client id and
username). Once ``max_failures`` is reached the key is locked for ``lockout_seconds`` and
``retry_after`` returns the remaining seconds, which the API sends as ``Retry-After`` with a 429.
A successful login calls ``reset``. Settings come from ``LOGIN_MAX_FAILED_ATTEMPTS`` and
``LOGIN_LOCKOUT_SECONDS``.

Depends on:
    - ``app.config``: ``Settings`` for the limits.
    - ``app.logger``: structured logging of Redis errors.
    - ``app.memory.redis_client``: shared Redis client.
    - ``redis``: counters, expiry and the error type.

Used by:
    - ``app.auth.login_service``: checks, records and resets around each login.
    - ``app.auth.factory``: builds it with ``from_settings``.
    - ``tests.test_login_throttle_and_guard``, ``tests.auth_support``.

Notes:
    - Fail open: if Redis is unreachable every method logs an error and the throttle allows the
      attempt, so brute-force protection is lost while Redis is down. Unlike the session
      store, which fails closed. The lock is per client and username, not per source address.
"""

from typing import Protocol

import redis

from app.config import Settings
from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.memory.redis_client import get_redis_client

KEY_PREFIX = "auth:login_failures"


class LoginThrottle(Protocol):
    """Interface for counting failed logins per key and locking the key when a limit is reached."""

    def retry_after(self, key: str) -> int:
        """Seconds the caller must wait, or 0 when attempts are allowed."""
        ...

    def record_failure(self, key: str) -> None:
        """Counts one failed attempt for the key."""
        ...

    def reset(self, key: str) -> None:
        """Clears the failure count, e.g. after a successful login."""
        ...


class RedisLoginThrottle:
    """Counts failed logins per key in Redis and locks the key once the limit is reached.

    If Redis is unreachable the throttle degrades to allowing attempts and logs an error;
    the conversation memory already degrades the same way.
    """

    def __init__(
        self,
        client: redis.Redis,
        max_failures: int,
        lockout_seconds: int,
        logger: Logger | None = None,
    ) -> None:
        self._client = client
        self._max_failures = max_failures
        self._lockout_seconds = lockout_seconds
        self._logger = logger or ConsoleLogger("LOGIN_THROTTLE")

    @classmethod
    def from_settings(cls, settings: Settings) -> "RedisLoginThrottle":
        """Builds the throttle from ``LOGIN_MAX_FAILED_ATTEMPTS`` and ``LOGIN_LOCKOUT_SECONDS``."""
        return cls(
            get_redis_client(), settings.LOGIN_MAX_FAILED_ATTEMPTS, settings.LOGIN_LOCKOUT_SECONDS
        )

    def retry_after(self, key: str) -> int:
        """Seconds until the key may try again, or 0. Returns 0 when Redis is unreachable."""
        redis_key = self._redis_key(key)
        try:
            count = int(self._client.get(redis_key) or 0)
            if count < self._max_failures:
                return 0
            return max(int(self._client.ttl(redis_key)), 1)
        except redis.RedisError as exc:
            self._logger.error("Login throttle unavailable", metadata={"error": str(exc)})
            return 0

    def record_failure(self, key: str) -> None:
        """Counts one failure and (re)starts the lockout window on the first and at-limit failures."""
        redis_key = self._redis_key(key)
        try:
            count = self._client.incr(redis_key)
            if count == 1 or count >= self._max_failures:
                self._client.expire(redis_key, self._lockout_seconds)
        except redis.RedisError as exc:
            self._logger.error("Login throttle unavailable", metadata={"error": str(exc)})

    def reset(self, key: str) -> None:
        """Clears the failure counter after a successful login."""
        try:
            self._client.delete(self._redis_key(key))
        except redis.RedisError as exc:
            self._logger.error("Login throttle unavailable", metadata={"error": str(exc)})

    @staticmethod
    def _redis_key(key: str) -> str:
        """Namespaced Redis key for a throttle key."""
        return f"{KEY_PREFIX}:{key}"
