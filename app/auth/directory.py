"""Read-only user directory interface and its record types.

Layer: auth, data access boundary. ``UserDirectory`` is the only way the auth code reads the
control database, which keeps login logic independent of SQL Server (swap in any store that
implements the protocol). Users are always looked up by the pair (client id, username), never by
username alone. ``ClientRecord`` and ``UserRecord`` are frozen value objects; ``UserRecord``
carries the password hash, the account state, the all-branches flag and the explicit branch
rights. Implementations signal an unreachable store with ``DirectoryUnavailableError``.

Depends on:
    - No project modules (standard library only).

Used by:
    - ``app.auth.sqlserver_directory``: SQL Server implementation.
    - ``app.auth.login_service``, ``app.auth.refresh_service``, ``app.auth.scope``,
      ``app.auth.factory``: consume the protocol and records.
    - ``tests.auth_support`` and the auth tests: in-memory fake directories.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ClientRecord:
    """A client (tenant) row of the control database: its id and whether it may sign in."""

    client_id: str
    is_active: bool


@dataclass(frozen=True)
class UserRecord:
    """A user row with password hash, account state, all-branches flag and branch rights."""

    client_id: str
    user_id: str
    username: str
    full_name: str
    role: str
    password_hash: str
    is_active: bool
    all_branches: bool
    branch_codes: tuple[str, ...]


class UserDirectory(Protocol):
    """Read-only view of the control database. Users are always looked up per client."""

    def find_client(self, client_id: str) -> ClientRecord | None:
        """Returns the client with this id, or None.

        Raises:
            DirectoryUnavailableError: the store is down or not configured.
        """
        ...

    def find_user(self, client_id: str, username: str) -> UserRecord | None:
        """Returns the user of this client with this username, or None.

        Raises:
            DirectoryUnavailableError: the store is down or not configured.
        """
        ...

    def ping(self) -> None:
        """Health check: returns if the store answers.

        Raises:
            DirectoryUnavailableError: the store is down or not configured.
        """
        ...
