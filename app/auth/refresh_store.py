"""Refresh-token storage in Redis with single-use rotation and reuse detection.

Layer: auth, session store. A refresh token is a random 384-bit string created by
``new_refresh_token``; only its SHA-256 hash (``hash_refresh_token``) is ever stored, so a
Redis dump does not reveal usable tokens. ``RefreshTokenStore`` is the interface and
``RedisRefreshTokenStore`` the implementation. Keys: ``auth:refresh:<hash>`` holds the
``RefreshSession`` (JSON) with the token lifetime; ``auth:refresh_used:<hash>`` remembers a token
that was already rotated; ``auth:refresh_revoked:<family>`` marks a login session as revoked.
``consume`` uses a token up atomically with ``GETDEL`` (Redis 6.2+), so two concurrent uses
cannot both succeed. Presenting a token that was already used returns ``REUSED`` and revokes
the whole family, which also kills the newest token (theft detection). ``revoke`` is logout.
A token whose family is revoked is treated as unknown. The family id is also the login session id
(``new_session_id``) carried by access tokens, and ``is_revoked`` lets every request check it, so
logout and theft detection end the access tokens of that session at once.

Depends on:
    - ``app.auth.errors``: ``SessionStoreUnavailableError``.
    - ``redis``: the client and ``RedisError``.

Used by:
    - ``app.auth.refresh_service``: peek, consume, save and revoke tokens.
    - ``app.auth.login_service``: ``new_session_id`` at login.
    - ``app.api.auth``: ``is_revoked`` on every authenticated request.
    - ``app.auth.factory``: builds ``RedisRefreshTokenStore`` from the shared Redis client.
    - ``tests.test_auth_refresh``, ``tests.auth_support``.

Notes:
    - Fail closed: any Redis error becomes ``SessionStoreUnavailableError`` (HTTP 503). There is
      no in-memory fallback, so sessions cannot start or renew without Redis.
    - The stored session holds no rights; branch rights are re-read on every renewal.
    - The used and revoked markers live for ``session_max_seconds`` so they outlast any token.
"""

import hashlib
import json
import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Protocol

import redis

from app.auth.errors import SessionStoreUnavailableError

REFRESH_TOKEN_BYTES = 48
_TOKEN_KEY = "auth:refresh"
_USED_KEY = "auth:refresh_used"
_REVOKED_KEY = "auth:refresh_revoked"


def new_refresh_token() -> str:
    """A fresh random refresh token (384 bits). Only its hash is ever stored."""
    return secrets.token_urlsafe(REFRESH_TOKEN_BYTES)


def new_session_id() -> str:
    """A fresh login-session (token family) id; access tokens carry it as ``sid``."""
    return uuid.uuid4().hex


def hash_refresh_token(token: str) -> str:
    """SHA-256 hex digest of a refresh token; this is the only form stored in Redis."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RefreshSession:
    """What a refresh token stands for. Rights are looked up again on every renewal."""

    family_id: str  # one login = one family; every rotation stays in the same family
    client_id: str
    username: str
    requested_branch: str | None  # the narrowing asked for at login, if any
    session_started_at: int  # epoch seconds of the original login


class ConsumeOutcome(str, Enum):
    """Result of using a token up: valid, unknown, or reused (family just revoked)."""

    VALID = "VALID"
    UNKNOWN = "UNKNOWN"  # never issued, expired, or its family was revoked
    REUSED = "REUSED"  # already rotated: the family has just been revoked


@dataclass(frozen=True)
class ConsumeResult:
    """Outcome of ``consume``; ``session`` is set only when the outcome is ``VALID``."""

    outcome: ConsumeOutcome
    session: RefreshSession | None = None


class RefreshTokenStore(Protocol):
    """Interface of the refresh-token store; implementations must make ``consume`` single use."""

    def save(self, token_hash: str, session: RefreshSession, ttl_seconds: int) -> None:
        """Stores a token's session under its hash for ``ttl_seconds``."""
        ...

    def peek(self, token_hash: str) -> RefreshSession | None:
        """Reads a live token without using it up."""
        ...

    def consume(self, token_hash: str) -> ConsumeResult:
        """Uses a token up exactly once. Presenting a used token revokes its whole family."""
        ...

    def revoke(self, token_hash: str) -> None:
        """Ends the login session this token belongs to (logout)."""
        ...

    def is_revoked(self, session_id: str) -> bool:
        """True once the login session was logged out or revoked for token reuse."""
        ...


class RedisRefreshTokenStore:
    """Refresh tokens in Redis, keyed by hash. Needs Redis 6.2+ (GETDEL).

    Redis being unreachable is an error, never a fallback: a session cannot be started
    or renewed without the store.
    """

    def __init__(self, client: redis.Redis, session_max_seconds: int) -> None:
        self._client = client
        self._session_max_seconds = session_max_seconds

    def save(self, token_hash: str, session: RefreshSession, ttl_seconds: int) -> None:
        """Writes the session JSON under the token hash with an expiry."""
        with _translate_redis_errors():
            self._client.set(
                f"{_TOKEN_KEY}:{token_hash}", json.dumps(asdict(session)), ex=ttl_seconds
            )

    def peek(self, token_hash: str) -> RefreshSession | None:
        """Reads a live token without using it up; None if missing or its family is revoked."""
        with _translate_redis_errors():
            raw = self._client.get(f"{_TOKEN_KEY}:{token_hash}")
            session = self._decode(raw)
            if session is None or self._client.exists(self._revoked_key(session.family_id)):
                return None
            return session

    def consume(self, token_hash: str) -> ConsumeResult:
        """Atomically uses the token up and marks it used. A reused token revokes its family."""
        with _translate_redis_errors():
            session = self._decode(self._client.getdel(f"{_TOKEN_KEY}:{token_hash}"))
            if session is None:
                return self._detect_reuse(token_hash)
            if self._client.exists(self._revoked_key(session.family_id)):
                return ConsumeResult(ConsumeOutcome.UNKNOWN)
            self._client.set(
                f"{_USED_KEY}:{token_hash}", session.family_id, ex=self._session_max_seconds
            )
            return ConsumeResult(ConsumeOutcome.VALID, session)

    def revoke(self, token_hash: str) -> None:
        """Logout: revokes the token's family; a token already used also revokes its family."""
        with _translate_redis_errors():
            session = self._decode(self._client.getdel(f"{_TOKEN_KEY}:{token_hash}"))
            if session is not None:
                self._revoke_family(session.family_id)
                return
            self._detect_reuse(token_hash)

    def is_revoked(self, session_id: str) -> bool:
        """Checks the family's revocation marker (one Redis ``EXISTS``)."""
        with _translate_redis_errors():
            return bool(self._client.exists(self._revoked_key(session_id)))

    def _detect_reuse(self, token_hash: str) -> ConsumeResult:
        """Checks the used marker; if found, revokes the family and reports ``REUSED``."""
        family_id = self._client.get(f"{_USED_KEY}:{token_hash}")
        if family_id is None:
            return ConsumeResult(ConsumeOutcome.UNKNOWN)
        self._revoke_family(family_id)
        return ConsumeResult(ConsumeOutcome.REUSED)

    def _revoke_family(self, family_id: str) -> None:
        """Marks a login session as revoked for the session's maximum lifetime."""
        self._client.set(self._revoked_key(family_id), "1", ex=self._session_max_seconds)

    @staticmethod
    def _revoked_key(family_id: str) -> str:
        """Redis key of a family's revocation marker."""
        return f"{_REVOKED_KEY}:{family_id}"

    @staticmethod
    def _decode(raw: str | None) -> RefreshSession | None:
        """Parses stored JSON into a ``RefreshSession``; None when nothing is stored."""
        if raw is None:
            return None
        return RefreshSession(**json.loads(raw))


@contextmanager
def _translate_redis_errors() -> Iterator[None]:
    """Turns Redis failures into SessionStoreUnavailableError."""
    try:
        yield
    except redis.RedisError as exc:
        raise SessionStoreUnavailableError("Session store is unavailable") from exc
