"""Access token (JWT) creation and verification, and validation of the JWT settings.

Layer: auth. ``build_token_settings`` validates configuration and raises
``AuthConfigurationError`` instead of starting unsafely: the algorithm must be supported,
HS* keys need at least 32 characters, RS*/ES* need ``JWT_VERIFYING_KEY``, and the lifetime must
be positive. A missing signing key is allowed only in development, where a random per-process
key is generated (tokens then die on restart and do not work across workers). ``TokenService``
issues tokens with claims ``iss``, ``aud``, ``sub`` (user id), ``tid`` (client id), ``name``,
``scope``, ``brs`` (branches), ``sid`` (login session), ``iat``, ``exp`` and ``jti``. ``verify``
needs no database call: the algorithm is pinned to the configured one (the token header cannot
choose), and signature, expiry, issuer, audience and the required claims are enforced. Claims are
then checked again: ``tid``, ``sub`` and ``sid`` must be non-empty strings, each branch must match the branch
pattern, and the scope must agree with the branch list (``BRANCHES`` needs branches, ``ALL``
needs none). Any failure raises ``InvalidTokenError`` with no detail about the cause.

Depends on:
    - ``app.auth.errors``: ``AuthConfigurationError``, ``InvalidTokenError``.
    - ``app.auth.models``: ``AccessScope`` and ``Principal``.
    - ``app.config``: ``Settings`` with the JWT values.
    - ``app.logger.console``: warning when the development key is generated.
    - ``jwt`` (PyJWT): encoding, decoding and validation.

Used by:
    - ``app.auth.factory``: builds the cached ``TokenService``.
    - ``app.auth.login_service``, ``app.auth.refresh_service``: issue access tokens.
    - ``app.api.auth``: verifies the bearer token on every protected request.
    - ``tests.test_auth_tokens`` and other auth tests.

Notes:
    - ``name`` is informational; nothing in the data path trusts them.
    - Whether the session behind ``sid`` was logged out or revoked is checked per request by
      ``app.api.auth`` (Redis), not here. Deactivation and rights changes take effect at the
      next refresh.
"""

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt

from app.auth.errors import AuthConfigurationError, InvalidTokenError
from app.auth.models import AccessScope, Principal
from app.config import Settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="Token_Service")

SYMMETRIC_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})
ASYMMETRIC_ALGORITHMS = frozenset({"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"})
MIN_SYMMETRIC_KEY_CHARS = 32
EPHEMERAL_KEY_BYTES = 48
DEVELOPMENT_ENV = "development"
REQUIRED_CLAIMS = ("exp", "iat", "iss", "aud", "sub", "tid", "sid")
_BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9]{1,10}$")


@dataclass(frozen=True)
class TokenSettings:
    """Validated JWT configuration: algorithm, keys, issuer, audience, lifetime and clock leeway."""

    algorithm: str
    signing_key: str
    verifying_key: str
    issuer: str
    audience: str
    ttl_seconds: int
    leeway_seconds: int


@dataclass(frozen=True)
class IssuedToken:
    """A signed access token and its lifetime in seconds."""

    access_token: str
    expires_in: int


def build_token_settings(settings: Settings) -> TokenSettings:
    """Validates the JWT configuration. Raises AuthConfigurationError rather than start unsafely."""
    algorithm = settings.JWT_ALGORITHM.upper()
    if algorithm not in SYMMETRIC_ALGORITHMS | ASYMMETRIC_ALGORITHMS:
        raise AuthConfigurationError(f"Unsupported JWT_ALGORITHM '{settings.JWT_ALGORITHM}'")

    signing_key = settings.JWT_SIGNING_KEY
    if not signing_key:
        if settings.APP_ENV.lower() != DEVELOPMENT_ENV or algorithm in ASYMMETRIC_ALGORITHMS:
            raise AuthConfigurationError("JWT_SIGNING_KEY must be set")
        signing_key = secrets.token_urlsafe(EPHEMERAL_KEY_BYTES)
        logger.warning(
            "JWT_SIGNING_KEY is not set: using a random key for this process only. "
            "Tokens stop working on restart and are not valid across several workers."
        )

    if algorithm in SYMMETRIC_ALGORITHMS:
        if len(signing_key) < MIN_SYMMETRIC_KEY_CHARS:
            raise AuthConfigurationError(
                f"JWT_SIGNING_KEY must be at least {MIN_SYMMETRIC_KEY_CHARS} characters"
            )
        verifying_key = signing_key
    else:
        verifying_key = settings.JWT_VERIFYING_KEY
        if not verifying_key:
            raise AuthConfigurationError(f"JWT_VERIFYING_KEY must be set for {algorithm}")

    if settings.ACCESS_TOKEN_TTL_SECONDS <= 0:
        raise AuthConfigurationError("ACCESS_TOKEN_TTL_SECONDS must be positive")

    return TokenSettings(
        algorithm=algorithm,
        signing_key=signing_key,
        verifying_key=verifying_key,
        issuer=settings.JWT_ISSUER,
        audience=settings.JWT_AUDIENCE,
        ttl_seconds=settings.ACCESS_TOKEN_TTL_SECONDS,
        leeway_seconds=settings.JWT_LEEWAY_SECONDS,
    )


class TokenService:
    """Creates and verifies access tokens. Verification needs no database access."""

    def __init__(self, config: TokenSettings) -> None:
        self._config = config

    def issue(self, principal: Principal) -> IssuedToken:
        """Signs an access token carrying the principal's client, user, scope, branches and session."""
        if not principal.session_id:
            raise ValueError("An access token must belong to a login session")
        now = datetime.now(timezone.utc)
        claims = {
            "iss": self._config.issuer,
            "aud": self._config.audience,
            "sub": principal.user_id,
            "tid": principal.client_id,
            "name": principal.full_name,
            "scope": principal.scope.value,
            "brs": list(principal.branches),
            "sid": principal.session_id,
            "iat": now,
            "exp": now + timedelta(seconds=self._config.ttl_seconds),
            "jti": uuid.uuid4().hex,
        }
        token = jwt.encode(claims, self._config.signing_key, algorithm=self._config.algorithm)
        return IssuedToken(access_token=token, expires_in=self._config.ttl_seconds)

    def verify(self, token: str) -> Principal:
        """Checks signature, expiry, issuer and audience, then reads the claims."""
        try:
            claims = jwt.decode(
                token,
                self._config.verifying_key,
                algorithms=[self._config.algorithm],  # pinned: the token header never chooses
                audience=self._config.audience,
                issuer=self._config.issuer,
                leeway=self._config.leeway_seconds,
                options={"require": list(REQUIRED_CLAIMS)},
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("Token rejected") from exc
        return self._principal_from(claims)

    @staticmethod
    def _principal_from(claims: dict) -> Principal:
        """Rebuilds a ``Principal`` from verified claims, rejecting malformed or inconsistent ones."""
        try:
            scope = AccessScope(claims["scope"])
            branches = tuple(claims.get("brs", ()))
            client_id, user_id, session_id = claims["tid"], claims["sub"], claims["sid"]
        except (KeyError, ValueError, TypeError) as exc:
            raise InvalidTokenError("Token claims are malformed") from exc
        valid = (
            all(isinstance(value, str) and value for value in (client_id, user_id, session_id))
            and all(isinstance(b, str) and _BRANCH_PATTERN.match(b) for b in branches)
            and (scope is AccessScope.BRANCHES) == bool(branches)
        )
        if not valid:
            raise InvalidTokenError("Token claims are malformed")
        return Principal(
            client_id=client_id,
            user_id=user_id,
            full_name=str(claims.get("name", "")),
            scope=scope,
            branches=branches,
            session_id=session_id,
        )
