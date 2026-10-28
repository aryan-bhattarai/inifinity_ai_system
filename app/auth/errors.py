"""Exceptions raised by the authentication layer.

Layer: auth. Every failure derives from ``AuthError`` so callers can catch the family, and the
API maps each subclass to exactly one HTTP status: invalid credentials 401, too many attempts
429 (``retry_after_seconds`` feeds ``Retry-After``), branch problems 403, unreachable control
database or session store 503, invalid refresh token 401. ``InvalidCredentialsError`` is
deliberately one error for unknown client, unknown user, wrong password and inactive account so
the caller cannot tell them apart. ``AuthConfigurationError`` is not an ``AuthError``: it
signals an unsafe or incomplete setup and must stop the service from starting.

Depends on:
    - No project modules.

Used by:
    - ``app.api.main``, ``app.api.auth``: translate errors to HTTP responses.
    - ``app.auth.*``: login, refresh, scope, directory, store and token services raise them.
    - ``tests.test_auth_*``, ``tests.test_sqlserver_directory``: assert on them.

Notes:
    - ``TenantMismatchError`` is defined here but nothing raises it today; ``app.api.auth``
      returns 403 for a client mismatch directly.
"""


class AuthError(Exception):
    """Base class for every authentication/authorization failure."""


class InvalidCredentialsError(AuthError):
    """Unknown client, unknown user, wrong password or inactive account (never distinguished)."""


class TooManyAttemptsError(AuthError):
    """Too many failed logins for this client and username."""

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many failed login attempts")
        self.retry_after_seconds = retry_after_seconds


class BranchNotPermittedError(AuthError):
    """The user has no right to the requested branch (or has no branch rights at all)."""


class TooManyBranchesError(AuthError):
    """The user's branch list is too long to place inside a token."""


class DirectoryUnavailableError(AuthError):
    """The control database cannot be reached or is not configured."""


class InvalidRefreshTokenError(AuthError):
    """The refresh token is unknown, expired, already used, revoked or no longer permitted."""


class SessionStoreUnavailableError(AuthError):
    """The refresh-token store (Redis) cannot be reached; sessions cannot be started or renewed."""


class InvalidTokenError(AuthError):
    """The token is malformed, forged, expired or addressed to someone else."""


class TenantMismatchError(AuthError):
    """The request names a different client than the one inside the verified token."""


class AuthConfigurationError(Exception):
    """Authentication is configured unsafely or incompletely; the service must not start."""
