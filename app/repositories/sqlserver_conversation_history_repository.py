from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.models.conversation_history import ConversationSummary, ConversationTurnView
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
        WHERE user_id = :user_id AND route NOT LIKE :quick_route_pattern
        GROUP BY conversation_id
        {having}
    ) AS g
    CROSS APPLY (
        SELECT TOP 1 t.user_message
        FROM dbo.conversation_turns AS t
        WHERE t.user_id = :user_id AND t.conversation_id = g.conversation_id
        ORDER BY t.created_at, t.turn_id
    ) AS f
    ORDER BY g.last_activity_at DESC
"""
_HAVING_BEFORE = "HAVING MAX(created_at) < :before"

_GET_TURNS_SQL = text(
    """
    SELECT turn_id, user_message, assistant_response, status, created_at
    FROM dbo.conversation_turns
    WHERE user_id = :user_id AND conversation_id = :conversation_id
    ORDER BY created_at, turn_id
    """
)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc)  # DATETIME2 stores naive UTC


class SqlServerConversationHistoryRepository(ConversationHistoryRepository):
    """SQL Server implementation. Needs SELECT on dbo.conversation_turns only."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def list_conversations(
        self, user_id: str, limit: int, before: datetime | None
    ) -> list[ConversationSummary]:
        params: dict[str, Any] = {
            "user_id": user_id,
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
                f"Failed to list conversations for user {user_id}"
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

    def get_turns(self, user_id: str, conversation_id: str) -> list[ConversationTurnView]:
        try:
            with self._engine.connect() as connection:
                rows = connection.execute(
                    _GET_TURNS_SQL,
                    {"user_id": user_id, "conversation_id": conversation_id},
                ).all()
        except SQLAlchemyError as exc:
            raise ConversationHistoryReadError(
                f"Failed to read conversation {conversation_id} for user {user_id}"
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
