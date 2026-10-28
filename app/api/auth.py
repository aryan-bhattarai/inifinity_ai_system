"""FastAPI dependency that turns a bearer access token into a ``UserContext``.

Layer: API / authentication. ``get_current_user`` reads the ``Authorization: Bearer`` header,
verifies the token with ``TokenService`` (signature, expiry, issuer, audience; no database or
Redis call) and returns the caller's ``UserContext``. A missing or invalid token gives 401 with
a generic message that does not say why. The client always comes from the signed token. An
optional ``X-Client-Id`` header is only a consistency check: if it differs from the token's
client the request is rejected with 403 and the mismatch is logged; it never selects a client.

Depends on:
    - ``app.auth.errors``: ``InvalidTokenError`` raised on any rejected token.
    - ``app.auth.factory``: ``get_token_service``, the cached token service.
    - ``app.auth.token_service``: ``TokenService`` type used for verification.
    - ``app.logger.console``: ``ConsoleLogger`` for the client-mismatch warning.
    - ``app.services.user_service``: ``UserContext`` returned to the route handlers.
    - ``fastapi``: ``HTTPBearer`` scheme, ``Depends``, ``Header`` and ``HTTPException``.

Used by:
    - ``app.api.main``: every chat, quick-question and conversation route depends on it.
    - ``tests.test_auth_api``, ``tests.test_conversation_history``: override or call it.

Notes:
    - ``HTTPBearer(auto_error=False)`` is used so missing credentials produce this module's own
      401 with a ``WWW-Authenticate: Bearer`` header.
"""

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.errors import InvalidTokenError
from app.auth.factory import get_token_service
from app.auth.token_service import TokenService
from app.logger.console import ConsoleLogger
from app.services.user_service import UserContext

CLIENT_ID_HEADER = "X-Client-Id"
BEARER_CHALLENGE = {"WWW-Authenticate": "Bearer"}

logger = ConsoleLogger(name="API_Auth")
bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail=detail, headers=BEARER_CHALLENGE
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    claimed_client_id: str | None = Header(default=None, alias=CLIENT_ID_HEADER),
    tokens: TokenService = Depends(get_token_service),
) -> UserContext:
    """Verifies the bearer token and returns who is calling. No database access.

    The client comes from the signed token only. If the request also names a client
    (header), it must match the token; it is never used to pick one.
    """
    if credentials is None:
        raise _unauthorized("Authentication required")
    try:
        principal = tokens.verify(credentials.credentials)
    except InvalidTokenError:
        raise _unauthorized("Could not validate credentials")

    if claimed_client_id is not None and claimed_client_id.lower() != principal.client_id.lower():
        logger.warning(
            "Client mismatch between token and request",
            metadata={
                "token_client_id": principal.client_id,
                "request_client_id": claimed_client_id,
                "user_id": principal.user_id,
            },
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return principal.to_user_context()
