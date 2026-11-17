"""Identity types shared by login and token handling.

Layer: auth. ``AccessScope`` says whether a session covers every branch of the client (``ALL``)
or only a listed set (``BRANCHES``). ``Principal`` is the verified identity carried by an access
token: client id, user id, display name, scope, branch codes (empty for ``ALL``) and the id of
the login session it belongs to.
``Principal.to_user_context`` converts it to the ``UserContext`` the agent and tools use, so the
rest of the system never sees auth internals.

Depends on:
    - ``app.services.user_service``: ``UserContext`` produced by ``to_user_context``.

Used by:
    - ``app.auth.scope``, ``app.auth.token_service``, ``app.auth.login_service``,
      ``app.auth.refresh_service``: build, sign and pass principals.
    - ``tests.test_auth_login``, ``tests.test_auth_refresh``, ``tests.test_auth_tokens``.
"""

from dataclasses import dataclass
from enum import Enum

from app.services.user_service import UserContext


class AccessScope(str, Enum):
    """How many branches a session covers: all of the client's, or an explicit list."""

    ALL = "ALL"  # every branch of the user's client
    BRANCHES = "BRANCHES"  # only the listed branches


@dataclass(frozen=True)
class Principal:
    """The verified identity carried by an access token."""

    client_id: str
    user_id: str
    full_name: str
    scope: AccessScope
    branches: tuple[str, ...] = ()  # empty when scope is ALL
    session_id: str = ""  # the login session; its logout or revocation ends this token too

    def to_user_context(self) -> UserContext:
        """Converts the verified identity into the ``UserContext`` used by the agent and tools."""
        return UserContext(
            user_id=self.user_id,
            full_name=self.full_name,
            allowed_branches=self.branches,
            client_id=self.client_id,
            all_branches=self.scope is AccessScope.ALL,
        )
