"""``AuthService``: the entry point for login, session renewal and logout.

Layer: auth, orchestration. ``login`` validates the shape of the client id and username, rejects
the request if the client and username are locked by the throttle, then authenticates:
the client and user are looked up in the control database, the password hash is always
verified (against a decoy hash when the client or user does not exist, so timing does not reveal
which part was wrong) and the client and account must be active. All failures raise the single
``InvalidCredentialsError`` and are counted by the throttle; success resets the counter. The
branch scope is then resolved (a requested branch can only narrow rights and must be an open
branch), a refresh session is started and an access token bound to that session is issued. ``refresh`` and ``logout`` delegate to ``RefreshService``.
Only the client and username are logged on a failure; the password never is.

Depends on:
    - ``app.auth.branch_catalog``: ``BranchCatalog`` (is a requested branch open).
    - ``app.auth.directory``: user directory interface and records.
    - ``app.auth.errors``: ``InvalidCredentialsError``, ``TooManyAttemptsError``.
    - ``app.auth.models``: ``Principal``.
    - ``app.auth.password``: ``PasswordHasher`` interface.
    - ``app.auth.refresh_service``: session start, renewal and end.
    - ``app.auth.scope``: ``build_principal``.
    - ``app.auth.throttle``: ``LoginThrottle`` interface.
    - ``app.auth.token_service``: access token issue.
    - ``app.logger``: structured logging.

Used by:
    - ``app.api.main``: the login, refresh and logout routes (via ``get_auth_service``).
    - ``app.auth.factory``: builds the cached instance.
    - ``tests.auth_support`` and ``tests.test_auth_login``.

Notes:
    - The throttle runs before any lookup, so a locked account is rejected without a
      database call. Dependencies are injected so the class is testable with fakes.
"""

import re
from dataclasses import dataclass

from app.auth.branch_catalog import BranchCatalog
from app.auth.directory import UserDirectory, UserRecord
from app.auth.errors import InvalidCredentialsError, TooManyAttemptsError
from app.auth.models import Principal
from app.auth.password import PasswordHasher
from app.auth.refresh_service import IssuedRefreshToken, RefreshService
from app.auth.refresh_store import new_session_id
from app.auth.scope import build_principal
from app.auth.throttle import LoginThrottle
from app.auth.token_service import IssuedToken, TokenService
from app.logger.base import Logger
from app.logger.console import ConsoleLogger

_CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TIMING_DECOY_PASSWORD = "timing-decoy"


@dataclass(frozen=True)
class LoginResult:
    """Outcome of a login or a session renewal: who, plus both tokens."""

    principal: Principal
    token: IssuedToken
    refresh: IssuedRefreshToken


class AuthService:
    """Verifies who is logging in and which branches they may work with, then issues tokens.

    The caller names the client here and nowhere else; after login the client comes
    from the signed token only. Renewal and logout are delegated to RefreshService.
    """

    def __init__(
        self,
        directory: UserDirectory,
        branches: BranchCatalog,
        hasher: PasswordHasher,
        tokens: TokenService,
        throttle: LoginThrottle,
        sessions: RefreshService,
        logger: Logger | None = None,
    ) -> None:
        self._directory = directory
        self._branches = branches
        self._hasher = hasher
        self._tokens = tokens
        self._throttle = throttle
        self._sessions = sessions
        self._logger = logger or ConsoleLogger("AUTH_SERVICE")
        self._decoy_hash = hasher.hash(_TIMING_DECOY_PASSWORD)

    def login(
        self, client_id: str, username: str, password: str, branch_id: str | None = None
    ) -> LoginResult:
        """Authenticates a user and starts a session.

        Args:
            client_id: Tenant the user belongs to; checked against a strict pattern.
            username: Login name, unique within the client.
            password: Plain password; verified against the stored hash and never logged.
            branch_id: Optional branch to narrow the session to.

        Returns:
            The principal, the access token and the first refresh token.

        Raises:
            InvalidCredentialsError: bad input, unknown client or user, wrong password or
                inactive account.
            TooManyAttemptsError: the client and username are locked out.
            BranchNotPermittedError: the branch is invalid or outside the user's rights.
            TooManyBranchesError: the user has too many branches for a token.
            DirectoryUnavailableError: the control database cannot be reached.
            SessionStoreUnavailableError: Redis cannot be reached.
        """
        if not _CLIENT_ID_PATTERN.match(client_id) or not username:
            raise InvalidCredentialsError()
        attempt_key = f"{client_id.lower()}:{username.lower()}"
        self._reject_if_locked(attempt_key)

        user = self._authenticate(client_id, username, password)
        if user is None:
            self._throttle.record_failure(attempt_key)
            self._logger.warning(
                "Login failed", metadata={"client_id": client_id, "username": username}
            )
            raise InvalidCredentialsError()
        self._throttle.reset(attempt_key)

        session_id = new_session_id()
        principal = build_principal(user, branch_id, self._branches, session_id)
        refresh = self._sessions.start(user, branch_id, session_id)
        self._logger.info(
            "Login succeeded",
            metadata={
                "client_id": client_id,
                "user_id": user.user_id,
                "scope": principal.scope.value,
            },
        )
        return LoginResult(
            principal=principal, token=self._tokens.issue(principal), refresh=refresh
        )

    def refresh(self, refresh_token: str) -> LoginResult:
        """Renews a session: a new access token and a new (single-use) refresh token."""
        renewed = self._sessions.renew(refresh_token)
        return LoginResult(
            principal=renewed.principal, token=renewed.access, refresh=renewed.refresh
        )

    def logout(self, refresh_token: str) -> None:
        """Ends the session of this refresh token; unknown tokens are ignored."""
        self._sessions.end(refresh_token)

    def _reject_if_locked(self, attempt_key: str) -> None:
        """Raises ``TooManyAttemptsError`` while the throttle reports a lockout."""
        retry_after = self._throttle.retry_after(attempt_key)
        if retry_after > 0:
            raise TooManyAttemptsError(retry_after)

    def _authenticate(self, client_id: str, username: str, password: str) -> UserRecord | None:
        """Returns the user only if client, account and password are all valid.

        The password hash is always computed, so the response time does not reveal
        whether the client or username exists.
        """
        client = self._directory.find_client(client_id)
        user = self._directory.find_user(client_id, username) if client else None
        stored_hash = user.password_hash if user else self._decoy_hash
        password_ok = self._hasher.verify(password, stored_hash)
        if not (client and client.is_active and user and user.is_active and password_ok):
            return None
        return user
