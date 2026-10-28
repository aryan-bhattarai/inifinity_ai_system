"""SQL Server implementation of the user directory (control database, read only).

Layer: auth, data access. ``SqlServerUserDirectory`` reads ``control.client``,
``control.app_user`` and ``control.user_branch_right`` with parameterised queries only; every
value, including client id and username, is a bound parameter and the statements are fixed
text. It needs SELECT on the control schema only. Any ``SQLAlchemyError`` becomes
``DirectoryUnavailableError`` so the API answers 503 without leaking database details.
``UnconfiguredUserDirectory`` is used when the control database settings are missing: every
lookup raises ``DirectoryUnavailableError`` (fail closed, login returns 503).

Depends on:
    - ``app.auth.directory``: protocol and record types implemented here.
    - ``app.auth.errors``: ``DirectoryUnavailableError``.
    - ``sqlalchemy``: engine, ``text`` queries, error type.

Used by:
    - ``app.auth.factory``: ``create_user_directory`` chooses between the two classes.
    - ``tests.test_sqlserver_directory``: tested against SQLite.

Notes:
    - The table DDL is in ``database/control/001_control_schema.sql``; the application never
      runs it. The password hash is read here but never logged.
"""

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.auth.directory import ClientRecord, UserDirectory, UserRecord
from app.auth.errors import DirectoryUnavailableError

# Table DDL lives in database/control/001_control_schema.sql. All values are bound parameters.
_CLIENT_SQL = text("SELECT client_id, is_active FROM control.client WHERE client_id = :client_id")
_USER_SQL = text(
    """
    SELECT client_id, user_id, username, full_name, role, password_hash, is_active, all_branches
    FROM control.app_user
    WHERE client_id = :client_id AND username = :username
    """
)
_BRANCHES_SQL = text(
    """
    SELECT branch_code FROM control.user_branch_right
    WHERE client_id = :client_id AND user_id = :user_id
    ORDER BY branch_code
    """
)


class SqlServerUserDirectory(UserDirectory):
    """SQL Server implementation. Needs SELECT on the control schema only."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def find_client(self, client_id: str) -> ClientRecord | None:
        """Looks up the client by exact id; None if absent. Query failures raise ``DirectoryUnavailableError``."""
        try:
            with self._engine.connect() as connection:
                row = connection.execute(_CLIENT_SQL, {"client_id": client_id}).first()
        except SQLAlchemyError as exc:
            raise DirectoryUnavailableError("Control database query failed") from exc
        if row is None:
            return None
        return ClientRecord(client_id=str(row.client_id), is_active=bool(row.is_active))

    def find_user(self, client_id: str, username: str) -> UserRecord | None:
        """Looks up the user by (client id, username) plus their branch rights; None if absent."""
        try:
            with self._engine.connect() as connection:
                row = connection.execute(
                    _USER_SQL, {"client_id": client_id, "username": username}
                ).first()
                if row is None:
                    return None
                branches = (
                    connection.execute(
                        _BRANCHES_SQL, {"client_id": client_id, "user_id": row.user_id}
                    )
                    .scalars()
                    .all()
                )
        except SQLAlchemyError as exc:
            raise DirectoryUnavailableError("Control database query failed") from exc
        return UserRecord(
            client_id=str(row.client_id),
            user_id=str(row.user_id),
            username=str(row.username),
            full_name=str(row.full_name),
            role=str(row.role),
            password_hash=str(row.password_hash),
            is_active=bool(row.is_active),
            all_branches=bool(row.all_branches),
            branch_codes=tuple(str(code) for code in branches),
        )

    def ping(self) -> None:
        """Runs ``SELECT 1``; raises ``DirectoryUnavailableError`` if the database does not answer."""
        try:
            with self._engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise DirectoryUnavailableError("Control database query failed") from exc


class UnconfiguredUserDirectory(UserDirectory):
    """Used when no control database is configured: every lookup fails closed."""

    def find_client(self, client_id: str) -> ClientRecord | None:
        """Always raises ``DirectoryUnavailableError`` (fail closed)."""
        raise DirectoryUnavailableError("Control database is not configured")

    def find_user(self, client_id: str, username: str) -> UserRecord | None:
        """Always raises ``DirectoryUnavailableError`` (fail closed)."""
        raise DirectoryUnavailableError("Control database is not configured")

    def ping(self) -> None:
        """Always raises ``DirectoryUnavailableError`` (fail closed)."""
        raise DirectoryUnavailableError("Control database is not configured")
