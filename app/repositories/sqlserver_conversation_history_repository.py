"""Server implementation of the conversation history read repository.

``SqlServerConversationHistoryRepository`` lists a user's chat conversations (grouped by
conversation id, excluding routes that start with the quick-question prefix, newest activity
first, optional ``HAVING`` cursor) and returns all turns of one conversation. Every query
filters on BOTH ``client_id`` and ``user_id`` as bound parameters (the subquery and the
``CROSS APPLY`` of the list query included), so an owner only sees their own rows even when
another client has a user with the same id; ``limit``, ``before`` and ids are bound too, and the
only interpolated SQL fragment is a constant chosen in code. The
SQL uses SQL Server specifics (``TOP``, ``CROSS APPLY``) isolated in this file. It needs SELECT
on ``dbo.conversation_turns`` only. DATETIME2 values are naive UTC and are converted to aware
UTC; read failures become ``ConversationHistoryReadError``. The ``client_id`` column and its
indexes come from ``database/migration/4_conversation_log_client.sql``, which must be applied
first.

Depends on:
    - ``app.models.conversation_history``, ``app.models.conversation_turn``: result models,
      ``TurnStatus`` and the quick-question route prefix.
    - ``app.repositories.conversation_history_repository``: the interface and read error.
    - ``sqlalchemy``: ``text`` statements, ``Engine`` and error types.

Used by:
    - ``app.repositories.factory``: constructed with the regular read engine.
    - ``tests/test_conversation_history.py`` (through the interface and fakes).
"""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.models.conversation_history import (
    ConversationOwner,
    ConversationSummary,
    ConversationTurnView,
)
from app.models.conversation_turn import QUICK_QUESTION_ROUTE_PREFIX, TurnStatus
from app.repositories.conversation_history_repository import (
    ConversationHistoryReadError,
    ConversationHistoryRepository,
)

# SQL Server specific (TOP, CROSS APPLY) and isolated here. All values are bound parameters;
# the only interpolated fragment is a constant chosen in code, never user input.
_LIST_CONVERSATIONS_SQL = """
    SELECT TOP (:limit)
        g.conversation_id, g.started_at, g.last_activity_at, g.turn_count, f.user_message
    FROM (
        SELECT conversation_id,
               MIN(created_at) AS started_at,
               MAX(created_at) AS last_activity_at,
               COUNT(*)        AS turn_count
        FROM dbo.conversation_turns
        WHERE client_id = :client_id AND user_id = :user_id
          AND route NOT LIKE :quick_route_pattern
        GROUP BY conversation_id
        {having}
    ) AS g
    CROSS APPLY (
        SELECT TOP 1 t.user_message
        FROM dbo.conversation_turns AS t
        WHERE t.client_id = :client_id AND t.user_id = :user_id
          AND t.conversation_id = g.conversation_id
        ORDER BY t.created_at, t.turn_id
    ) AS f
    ORDER BY g.last_activity_at DESC
"""
_HAVING_BEFORE = "HAVING MAX(created_at) < :before"

_GET_TURNS_SQL = text(
    """
    SELECT turn_id, user_message, assistant_response, status, created_at
    FROM dbo.conversation_turns
    WHERE client_id = :client_id AND user_id = :user_id AND conversation_id = :conversation_id
    ORDER BY created_at, turn_id
    """
)


def _as_utc(value: datetime) -> datetime:
    """Mark a naive DATETIME2 value (stored as UTC) as timezone-aware UTC."""
    return value.replace(tzinfo=timezone.utc)  # DATETIME2 stores naive UTC


class SqlServerConversationHistoryRepository(ConversationHistoryRepository):
    """SQL Server implementation. Needs SELECT on dbo.conversation_turns only."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def list_conversations(
        self, owner: ConversationOwner, limit: int, before: datetime | None
    ) -> list[ConversationSummary]:
        """List this owner's chat conversations, newest activity first.

        Raises:
            ConversationHistoryReadError: if the query fails.
        """
        params: dict[str, Any] = {
            "client_id": owner.client_id,
            "user_id": owner.user_id,
            "limit": limit,
            "quick_route_pattern": f"{QUICK_QUESTION_ROUTE_PREFIX}:%",
        }
        having = ""
        if before is not None:
            having = _HAVING_BEFORE
            params["before"] = before.astimezone(timezone.utc).replace(tzinfo=None)
        statement = text(_LIST_CONVERSATIONS_SQL.format(having=having))

        try:
            with self._engine.connect() as connection:
                rows = connection.execute(statement, params).all()
        except SQLAlchemyError as exc:
            raise ConversationHistoryReadError(
                f"Failed to list conversations for user {owner.user_id}"
            ) from exc

        return [
            ConversationSummary(
                conversation_id=str(row.conversation_id).lower(),
                first_message=row.user_message,
                started_at=_as_utc(row.started_at),
                last_activity_at=_as_utc(row.last_activity_at),
                turn_count=row.turn_count,
            )
            for row in rows
        ]

    def get_turns(
        self, owner: ConversationOwner, conversation_id: str
    ) -> list[ConversationTurnView]:
        """Return all turns of one of this owner's conversations, oldest first.

        Raises:
            ConversationHistoryReadError: if the query fails.
        """
        try:
            with self._engine.connect() as connection:
                rows = connection.execute(
                    _GET_TURNS_SQL,
                    {
                        "client_id": owner.client_id,
                        "user_id": owner.user_id,
                        "conversation_id": conversation_id,
                    },
                ).all()
        except SQLAlchemyError as exc:
            raise ConversationHistoryReadError(
                f"Failed to read conversation {conversation_id} for user {owner.user_id}"
            ) from exc

        return [
            ConversationTurnView(
                turn_id=row.turn_id,
                user_message=row.user_message,
                assistant_response=row.assistant_response,
                status=TurnStatus(row.status),
                created_at=_as_utc(row.created_at),
            )
            for row in rows
        ]
