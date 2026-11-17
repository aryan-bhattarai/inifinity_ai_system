"""Which branches exist and are open: the interface login uses before narrowing to a branch.

Layer: auth, data access boundary. ``BranchCatalog`` answers one question, "is this branch code
an open branch of this client?", so a session can never be narrowed to a branch that does not
exist or is closed (even for a user with all-branch rights). ``SqlServerBranchCatalog`` reads
``DIM_BRANCH`` of the data database with a fixed, parameterised query; any ``SQLAlchemyError``
becomes ``DirectoryUnavailableError`` (HTTP 503, fail closed).

Depends on:
    - ``app.auth.errors``: ``DirectoryUnavailableError``.
    - ``sqlalchemy``: engine, ``text`` query, error type.

Used by:
    - ``app.auth.scope``: checks a requested branch.
    - ``app.auth.factory``: builds ``SqlServerBranchCatalog`` on the data engine.
    - ``tests.auth_support``: in-memory fake.

Notes:
    - Every client served today shares one data database (``DATA_SOURCE_CLIENT_IDS``), so the
      client id is not part of the query yet. It is in the interface so a per-client data source
      can be added without changing any caller.
"""

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.auth.errors import DirectoryUnavailableError

_OPEN_BRANCH_SQL = text(
    "SELECT 1 FROM DIM_BRANCH WHERE branch_code = :branch_code AND is_active = 1"
)


class BranchCatalog(Protocol):
    """Read-only view of a client's branches."""

    def is_open_branch(self, client_id: str, branch_code: str) -> bool:
        """True when the branch exists for this client and is active.

        Raises:
            DirectoryUnavailableError: the store cannot be reached.
        """
        ...


class SqlServerBranchCatalog(BranchCatalog):
    """``DIM_BRANCH`` of the shared data database. Needs SELECT on that table only."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def is_open_branch(self, client_id: str, branch_code: str) -> bool:
        """Looks the branch up by exact code; query failures raise ``DirectoryUnavailableError``."""
        try:
            with self._engine.connect() as connection:
                row = connection.execute(_OPEN_BRANCH_SQL, {"branch_code": branch_code}).first()
        except SQLAlchemyError as exc:
            raise DirectoryUnavailableError("Branch lookup failed") from exc
        return row is not None
