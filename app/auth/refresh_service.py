"""Login sessions: start, renew (rotate) and end, built on the refresh-token store.

Layer: auth. ``RefreshService.start`` creates a session family at login (its id is the login
session id the access tokens carry) and issues the first refresh token. ``renew`` exchanges a valid refresh token for a new access token and a new
refresh token. Order of checks: the token must be live in the store (an unknown or reused token
is passed to ``consume`` so reuse revokes the family, then rejected); the absolute session limit
must not have passed; the user is re-read from the control database and the branch rules are
re-applied (inactive client or user, or a removed or invalid branch right, give
``InvalidRefreshTokenError``); only then is the old token consumed, so a control-database outage
does not burn the token. The new refresh token's lifetime is the inactivity limit, capped by
the time left in the session. ``end`` is logout and ignores unknown tokens.

Depends on:
    - ``app.auth.branch_catalog``: ``BranchCatalog``, the requested branch must still be open.
    - ``app.auth.directory``: ``UserDirectory`` and ``UserRecord`` for the per-renewal re-read.
    - ``app.auth.errors``: branch errors and ``InvalidRefreshTokenError``.
    - ``app.auth.models``: ``Principal``.
    - ``app.auth.refresh_store``: store interface and token helpers.
    - ``app.auth.scope``: ``build_principal`` re-applies the branch rules.
    - ``app.auth.token_service``: issues the new access token.
    - ``app.logger``: structured logging (no tokens are logged).

Used by:
    - ``app.auth.login_service``: ``AuthService`` delegates start, renew and end.
    - ``app.auth.factory``: wiring.
    - ``tests.test_auth_refresh``, ``tests.auth_support``.

Notes:
    - The clock is injectable for tests.
    - Between peek and consume another request may use the same token; the atomic consume
      then fails and the renewal is rejected.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from app.auth.branch_catalog import BranchCatalog
from app.auth.directory import UserDirectory, UserRecord
from app.auth.errors import (
    BranchNotPermittedError,
    InvalidRefreshTokenError,
    TooManyBranchesError,
)
from app.auth.models import Principal
from app.auth.refresh_store import (
    ConsumeOutcome,
    RefreshSession,
    RefreshTokenStore,
    hash_refresh_token,
    new_refresh_token,
)
from app.auth.scope import build_principal
from app.auth.token_service import IssuedToken, TokenService
from app.logger.base import Logger
from app.logger.console import ConsoleLogger


@dataclass(frozen=True)
class IssuedRefreshToken:
    """A new refresh token (the plain value, returned to the client once) and its lifetime."""

    token: str
    expires_in: int


@dataclass(frozen=True)
class RenewedSession:
    """Result of a renewal: re-resolved principal, new access token and new refresh token."""

    principal: Principal
    access: IssuedToken
    refresh: IssuedRefreshToken


class RefreshService:
    """Starts, renews and ends login sessions.

    A refresh token is single use: renewing it returns a new one and the old one stops
    working. Presenting an old one again is treated as theft and ends the whole session.
    Every renewal re-reads the user from the control database, so deactivated users and
    changed rights take effect at the next renewal.
    """

    def __init__(
        self,
        directory: UserDirectory,
        branches: BranchCatalog,
        tokens: TokenService,
        store: RefreshTokenStore,
        token_ttl_seconds: int,
        session_max_seconds: int,
        clock: Callable[[], float] = time.time,
        logger: Logger | None = None,
    ) -> None:
        self._directory = directory
        self._branches = branches
        self._tokens = tokens
        self._store = store
        self._token_ttl_seconds = token_ttl_seconds
        self._session_max_seconds = session_max_seconds
        self._clock = clock
        self._logger = logger or ConsoleLogger("REFRESH_SERVICE")

    def start(
        self, user: UserRecord, requested_branch: str | None, session_id: str
    ) -> IssuedRefreshToken:
        """Begins the session ``session_id`` for a user who has just logged in."""
        now = int(self._clock())
        session = RefreshSession(
            family_id=session_id,
            client_id=user.client_id,
            username=user.username,
            requested_branch=requested_branch,
            session_started_at=now,
        )
        return self._issue(session, now)

    def renew(self, refresh_token: str) -> RenewedSession:
        """Exchanges a valid refresh token for a new access token and a new refresh token."""
        token_hash = hash_refresh_token(refresh_token)
        session = self._store.peek(token_hash)
        if session is None:
            self._store.consume(token_hash)  # a reused token revokes its session here
            raise InvalidRefreshTokenError()
        now = int(self._clock())
        if now - session.session_started_at >= self._session_max_seconds:
            raise InvalidRefreshTokenError()

        principal = self._current_principal(session)  # before consuming: an outage keeps the token
        if self._store.consume(token_hash).outcome is not ConsumeOutcome.VALID:
            raise InvalidRefreshTokenError()

        self._logger.info(
            "Session renewed",
            metadata={"client_id": session.client_id, "user_id": principal.user_id},
        )
        return RenewedSession(
            principal=principal,
            access=self._tokens.issue(principal),
            refresh=self._issue(session, now),
        )

    def end(self, refresh_token: str) -> None:
        """Logout: the session can no longer be renewed. Unknown tokens are ignored."""
        self._store.revoke(hash_refresh_token(refresh_token))

    def _current_principal(self, session: RefreshSession) -> Principal:
        """Re-reads client and user and re-applies the branch rules.

        Any failure is reported as an invalid refresh token.
        """
        client = self._directory.find_client(session.client_id)
        user = self._directory.find_user(session.client_id, session.username)
        if not (client and client.is_active and user and user.is_active):
            raise InvalidRefreshTokenError()
        try:
            return build_principal(
                user, session.requested_branch, self._branches, session.family_id
            )
        except (BranchNotPermittedError, TooManyBranchesError) as exc:
            raise InvalidRefreshTokenError() from exc

    def _issue(self, session: RefreshSession, now: int) -> IssuedRefreshToken:
        """Creates and stores a refresh token, capped by the session's absolute limit."""
        remaining = session.session_started_at + self._session_max_seconds - now
        ttl_seconds = max(1, min(self._token_ttl_seconds, remaining))
        token = new_refresh_token()
        self._store.save(hash_refresh_token(token), session, ttl_seconds)
        return IssuedRefreshToken(token=token, expires_in=ttl_seconds)
