"""Per-user request rate limiting shared by every API worker (Redis, fixed window).

API layer. ``parse_rate_limit`` turns a setting such as ``"20/minute"`` into a ``RateRule``.
``RedisRateLimiter.check`` counts one request for an identity (``client:user``) in the current
window and says whether it is still allowed and, if not, how many seconds to wait. The counter and
its expiry are created and incremented in one Redis transaction, so a crash can never leave a
counter without an expiry. If Redis is unreachable the limiter lets the request through and logs an
error: the limit protects cost and capacity, while access control itself does not depend on it.
``enforce_rate_limit`` is the FastAPI dependency for the expensive routes; it answers HTTP 429 with a
``Retry-After`` header. ``get_rate_limiter`` builds the process-wide limiter from the settings.

Depends on:
    - ``app.api.auth``: ``get_current_user`` (the identity being limited comes from the token).
    - ``app.config``: ``RATE_LIMIT`` and ``RATE_LIMIT_ENABLED``.
    - ``app.logger``: ``ConsoleLogger``.
    - ``app.memory.redis_client``: the shared Redis client.
    - ``app.services.user_service``: ``UserContext``.

Used by:
    - ``app.api.main``: chat routes depend on ``enforce_rate_limit``.
    - ``app.startup_checks``: validates the setting with ``parse_rate_limit``.
    - ``tests/test_rate_limit.py``.

Notes:
    - Fixed window: a burst at a window edge can reach twice the limit across the boundary.
    - Keys are ``rate:<client>:<user>`` so one client's users never share a counter with another's.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

import redis
from fastapi import Depends, HTTPException

from app.api.auth import get_current_user
from app.config import get_settings
from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.memory.redis_client import get_redis_client
from app.services.user_service import UserContext

KEY_PREFIX = "rate"
WINDOW_SECONDS = {"second": 1, "minute": 60, "hour": 3600}
_RULE_PATTERN = re.compile(r"^\s*(\d+)\s*/\s*(second|minute|hour)\s*$")


@dataclass(frozen=True)
class RateRule:
    """At most ``limit`` requests per ``window_seconds``."""

    limit: int
    window_seconds: int


@dataclass(frozen=True)
class RateDecision:
    """Whether a request may proceed and, when it may not, how long to wait."""

    allowed: bool
    retry_after_seconds: int = 0


def parse_rate_limit(text: str) -> RateRule:
    """Parses ``"<count>/<second|minute|hour>"``; raises ``ValueError`` on anything else."""
    match = _RULE_PATTERN.match(text or "")
    if not match or int(match.group(1)) < 1:
        raise ValueError(f"'{text}' is not of the form <count>/<second|minute|hour>")
    return RateRule(limit=int(match.group(1)), window_seconds=WINDOW_SECONDS[match.group(2)])


class RedisRateLimiter:
    """Fixed-window counter per identity, stored in Redis so all workers share it."""

    def __init__(self, client: redis.Redis, rule: RateRule, logger: Logger | None = None) -> None:
        self._client = client
        self._rule = rule
        self._logger = logger or ConsoleLogger("RATE_LIMIT")

    def check(self, identity: str) -> RateDecision:
        """Counts one request for ``identity``; fails open (and logs) if Redis is unavailable."""
        key = f"{KEY_PREFIX}:{identity}"
        try:
            pipe = self._client.pipeline(transaction=True)
            pipe.set(key, 0, ex=self._rule.window_seconds, nx=True)
            pipe.incr(key)
            pipe.ttl(key)
            _, count, ttl = pipe.execute()
        except redis.RedisError as exc:
            self._logger.error("Rate limiter unavailable", metadata={"error": str(exc)})
            return RateDecision(allowed=True)
        if count > self._rule.limit:
            return RateDecision(allowed=False, retry_after_seconds=max(int(ttl), 1))
        return RateDecision(allowed=True)


@lru_cache
def get_rate_limiter() -> RedisRateLimiter | None:
    """The process-wide limiter, or None when ``RATE_LIMIT_ENABLED`` is false."""
    settings = get_settings()
    if not settings.RATE_LIMIT_ENABLED:
        return None
    return RedisRateLimiter(get_redis_client(), parse_rate_limit(settings.RATE_LIMIT))


def enforce_rate_limit(
    user: UserContext = Depends(get_current_user),
    limiter: RedisRateLimiter | None = Depends(get_rate_limiter),
) -> UserContext:
    """FastAPI dependency: returns the user, or raises HTTP 429 when they are over the limit."""
    if limiter is not None:
        decision = limiter.check(f"{user.client_id}:{user.user_id}")
        if not decision.allowed:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Try again later.",
                headers={"Retry-After": str(decision.retry_after_seconds)},
            )
    return user
