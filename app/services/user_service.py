"""Resolve a user id into branch permissions and enforce branch access control.

Defines ``UserContext`` (an immutable record of user id, full name, allowed branch codes,
tenant ``client_id`` and an ``all_branches`` flag) and ``UserService`` that queries the COPOMIS
core banking tables for a user's latest active branch assignments (``get_user_context``), lists
active users (``list_users``) and active branches (``list_branches``). All queries are
parameterized or constant.

SECURITY: this is the single source of truth for branch permissions. Every data query must be
validated against the user's context before returning results. ``UserContext.validate_branch``
rejects a branch the user cannot access with ``PermissionError`` (and logs the denial),
auto-scopes a single-branch user, and raises when the user has no branch rights.
``get_branch_filter_codes`` always validates first and returns the list to filter by: one
branch, all allowed branches, or ``None`` (no filter) only for ``all_branches`` users, meaning
every branch of that client's own data source. ``client_id`` is empty only in the legacy
single-client demo; ``UserService.get_user_context`` itself does not set it.

Depends on:
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``app.services.database_service``: ``DatabaseService`` engine provider.
    - ``sqlalchemy``: ``text`` with bound parameters.

Used by:
    - ``app.api.auth``, ``app.api.main``, ``app.api.quick_questions_handler``,
      ``app.auth.models``: carry or use ``UserContext`` as the authenticated principal.
    - ``app.tools.copomis_tools``: branch validation before data access.
    - ``streamlit_app.py`` and ``scripts/run_50_questions_trace.py``: use ``UserService``.
    - ``tests/test_tenancy.py``, ``tests/test_quick_questions.py``,
      ``tests/test_conversation_history.py``.

Notes:
    - ``from __future__ import annotations`` must stay directly after this docstring.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from app.logger.console import ConsoleLogger
from app.services.database_service import DatabaseService

logger = ConsoleLogger(name="User_Service")


@dataclass(frozen=True)
class UserContext:
    """Immutable user context for branch access control."""

    user_id: str
    full_name: str
    allowed_branches: tuple[str, ...]  # Immutable tuple of branch codes
    client_id: str = ""  # Tenant this user belongs to; empty only for the legacy single-client demo
    all_branches: bool = False  # True = every branch of the client (allowed_branches is then empty)

    @property
    def is_multi_branch(self) -> bool:
        """True for all-branch users and for users with more than one allowed branch."""
        return self.all_branches or len(self.allowed_branches) > 1

    @property
    def branch_display(self) -> str:
        """Human-readable branch list for prompts."""
        if self.all_branches:
            return "ALL"
        return ", ".join(self.allowed_branches)

    def has_access(self, branch_code: str) -> bool:
        """Check if the user is authorized to access a specific branch."""
        return self.all_branches or branch_code in self.allowed_branches

    def validate_branch(self, branch_code: str | None) -> str | None:
        """Validate and enforce branch access.

        Returns:
            The validated branch_code if allowed, or None if no branch specified.

        Raises:
            PermissionError: If the user tries to access an unauthorized branch.
        """
        if branch_code is None:
            # No branch specified
            if not self.all_branches and not self.allowed_branches:
                raise PermissionError(
                    f"Access denied: User '{self.full_name}' has no branch rights."
                )
            if not self.is_multi_branch:
                # Single-branch user: auto-scope to their only branch
                return self.allowed_branches[0]
            # Multi-branch user: return None (caller decides behavior)
            return None

        # Branch specified: validate access
        if not self.has_access(branch_code):
            logger.warning(
                "Branch access denied",
                metadata={
                    "user_id": self.user_id,
                    "requested_branch": branch_code,
                    "allowed_branches": list(self.allowed_branches),
                },
            )
            raise PermissionError(
                f"Access denied: User '{self.full_name}' is not authorized "
                f"to access branch '{branch_code}'. "
                f"Allowed branches: {self.branch_display}"
            )
        return branch_code

    def get_branch_filter_codes(self, branch_code: str | None) -> list[str] | None:
        """Get the list of branch codes to filter by.

        For single-branch users: always returns their single branch.
        For multi-branch users with branch_code specified: returns that branch.
        For multi-branch users without branch_code: returns all allowed branches.
        For all-branch users without branch_code: returns None, meaning no branch filter
        (every branch of the client's own data source).

        This method ALWAYS validates access first.
        """
        validated = self.validate_branch(branch_code)
        if validated:
            return [validated]
        if self.all_branches:
            return None
        # Multi-branch, no specific branch requested: return all allowed
        return list(self.allowed_branches)


class UserService:
    """Service for resolving user identities and branch permissions."""

    _USER_BRANCH_QUERY = """
        WITH LatestAssignment AS (
            SELECT
                U.USER_ID,
                U.FULL_NAME,
                UB.BR_CODE,
                UM.EFFECT_DATE,
                ROW_NUMBER() OVER (
                    PARTITION BY UB.BR_CODE, U.USER_ID
                    ORDER BY EFFECT_DATE DESC
                ) AS RN
            FROM USER_RIGHTS_ASSIGN_MAST UM
                INNER JOIN USERS U ON UM.USER_ID = U.USER_ID
                INNER JOIN USER_RIGHTS_ASSIGN_BRANCH UB
                    ON UB.USER_RIGHTS_ASSIGN_MAST_ID = UM.TRAN_ID
            WHERE U.STATUS = '1'
        )
        SELECT USER_ID, FULL_NAME, BR_CODE
        FROM LatestAssignment
        WHERE RN = 1 AND USER_ID = :user_id
        ORDER BY BR_CODE
    """

    _ALL_USERS_QUERY = """
        WITH LatestAssignment AS (
            SELECT
                U.USER_ID,
                U.FULL_NAME,
                UB.BR_CODE,
                UM.EFFECT_DATE,
                ROW_NUMBER() OVER (
                    PARTITION BY UB.BR_CODE, U.USER_ID
                    ORDER BY EFFECT_DATE DESC
                ) AS RN
            FROM USER_RIGHTS_ASSIGN_MAST UM
                INNER JOIN USERS U ON UM.USER_ID = U.USER_ID
                INNER JOIN USER_RIGHTS_ASSIGN_BRANCH UB
                    ON UB.USER_RIGHTS_ASSIGN_MAST_ID = UM.TRAN_ID
            WHERE U.STATUS = '1'
        )
        SELECT USER_ID, FULL_NAME,
               STRING_AGG(BR_CODE, ',') AS BRANCHES
        FROM LatestAssignment
        WHERE RN = 1
        GROUP BY USER_ID, FULL_NAME
        ORDER BY FULL_NAME
    """

    _BRANCH_INFO_QUERY = """
        SELECT branch_code, branch_name
        FROM DIM_BRANCH
        WHERE is_active = 1
        ORDER BY branch_code
    """

    def __init__(self, db: DatabaseService | None = None) -> None:
        self.db = db or DatabaseService()

    def get_user_context(self, user_id: str) -> UserContext:
        """Resolve a USER_ID into a UserContext with branch permissions.

        Raises:
            ValueError: If the user_id is not found or has no branch assignments.
        """
        with self.db.engine.connect() as conn:
            rows = conn.execute(text(self._USER_BRANCH_QUERY), {"user_id": user_id}).fetchall()

        if not rows:
            raise ValueError(f"User '{user_id}' not found or has no active branch assignments.")

        full_name = rows[0][1]
        branches = tuple(sorted(set(str(r[2]) for r in rows)))

        ctx = UserContext(
            user_id=user_id,
            full_name=full_name,
            allowed_branches=branches,
        )
        logger.info(
            "User context resolved",
            metadata={
                "user_id": user_id,
                "full_name": full_name,
                "branches": list(branches),
            },
        )
        return ctx

    def list_users(self) -> list[dict[str, Any]]:
        """List all active users with their branch assignments.

        Returns list of dicts: [{user_id, full_name, branches}, ...]
        """
        with self.db.engine.connect() as conn:
            rows = conn.execute(text(self._ALL_USERS_QUERY)).fetchall()

        return [
            {
                "user_id": str(r[0]).strip(),
                "full_name": str(r[1]).strip(),
                "branches": str(r[2]).split(","),
            }
            for r in rows
        ]

    def list_branches(self) -> list[dict[str, str]]:
        """List all active branches."""
        with self.db.engine.connect() as conn:
            rows = conn.execute(text(self._BRANCH_INFO_QUERY)).fetchall()
        return [{"branch_code": str(r[0]), "branch_name": str(r[1])} for r in rows]
