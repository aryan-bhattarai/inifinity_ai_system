"""Server implementation of the conversation log write repository.

``SqlServerConversationRepository.add`` inserts one turn into ``dbo.conversation_turns`` with a
single parameterized INSERT inside a transaction; all values are bound parameters. It needs only
INSERT rights on that table (the table DDL is in ``database/migration/3_conversation_log.sql``).
Timestamps are stored as naive UTC (DATETIME2), the model and cost lists are stored as JSON
text, and any ``SQLAlchemyError`` is wrapped in ``ConversationLogWriteError``. Every row stores
the record's ``client_id`` next to its ``user_id``; the column comes from
``database/migration/4_conversation_log_client.sql``, which must be applied before this version
is deployed (until then the INSERT fails and the turn is logged as not persisted).

Depends on:
    - ``app.models.conversation_turn``: ``ConversationTurnRecord``.
    - ``app.repositories.conversation_repository``: the interface and write error.
    - ``sqlalchemy``: ``text`` statement, ``Engine`` and error types.

Used by:
    - ``app.repositories.factory``: constructed with the audit engine.
    - ``tests/test_conversation_log.py``: tested with a fake engine.
"""

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.models.conversation_turn import ConversationTurnRecord
from app.repositories.conversation_repository import (
    ConversationLogRepository,
    ConversationLogWriteError,
)

# Parameterized INSERT only. Table DDL lives in database/migration/3_conversation_log.sql.
INSERT_TURN_SQL = text(
    """
    INSERT INTO dbo.conversation_turns (
        conversation_id, client_id, user_id, user_full_name, user_message, assistant_response,
        route, status, created_at, latency_ms, input_tokens, output_tokens,
        total_tokens, cost_usd, models_used, llm_calls, pricing_version
    ) VALUES (
        :conversation_id, :client_id, :user_id, :user_full_name, :user_message, :assistant_response,
        :route, :status, :created_at, :latency_ms, :input_tokens, :output_tokens,
        :total_tokens, :cost_usd, :models_used, :llm_calls, :pricing_version
    )
    """
)


class SqlServerConversationRepository(ConversationLogRepository):
    """SQL Server implementation. Needs only INSERT rights on dbo.conversation_turns."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, record: ConversationTurnRecord) -> None:
        """Insert one turn in its own transaction.

        Raises:
            ConversationLogWriteError: if the database rejects or fails the insert.
        """
        try:
            with self._engine.begin() as connection:
                connection.execute(INSERT_TURN_SQL, self._to_params(record))
        except SQLAlchemyError as exc:
            raise ConversationLogWriteError(
                f"Failed to persist conversation turn for user {record.user_id}"
            ) from exc

    @staticmethod
    def _to_params(record: ConversationTurnRecord) -> dict[str, Any]:
        """Map a record to bound parameters (naive UTC time, JSON text for lists)."""
        return {
            "conversation_id": record.conversation_id,
            "client_id": record.client_id,
            "user_id": record.user_id,
            "user_full_name": record.user_full_name,
            "user_message": record.user_message,
            "assistant_response": record.assistant_response,
            "route": record.route,
            "status": record.status.value,
            "created_at": record.created_at.replace(tzinfo=None),  # DATETIME2 holds naive UTC
            "latency_ms": record.latency_ms,
            "input_tokens": record.input_tokens,
            "output_tokens": record.output_tokens,
            "total_tokens": record.total_tokens,
            "cost_usd": record.cost_usd,
            "models_used": json.dumps(list(record.models_used)),
            "llm_calls": json.dumps(
                [
                    {
                        "model": call.usage.model,
                        "input_tokens": call.usage.input_tokens,
                        "output_tokens": call.usage.output_tokens,
                        "usage_reported": call.usage.usage_reported,
                        "priced": call.priced,
                        "cost_usd": str(call.cost_usd),
                    }
                    for call in record.llm_calls
                ]
            ),
            "pricing_version": record.pricing_version,
        }
