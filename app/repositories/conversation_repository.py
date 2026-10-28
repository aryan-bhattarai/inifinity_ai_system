"""Write-side interface for the durable conversation log.

Defines ``ConversationLogRepository`` (an append-only store with a single ``add`` method that
persists one ``ConversationTurnRecord``) and ``ConversationLogWriteError`` raised when a record
cannot be stored. Business code depends on this interface only, so the backing store (SQL
Server today) can be replaced. The write path is separate from the history read path on
purpose, so each can run under least-privilege database credentials.

Depends on:
    - ``app.models.conversation_turn``: ``ConversationTurnRecord``.

Used by:
    - ``app.repositories.sqlserver_conversation_repository``: SQL Server implementation.
    - ``app.repositories.factory``: returns it from ``create_conversation_log_repository``.
    - ``app.services.direct_turn_log_service``: writes quick-question and failed turns.
    - ``app.agent.graph`` and ``app.agent.nodes.persist_conversation_node``: persist graph turns.
    - ``tests/test_conversation_log.py``.
"""

from abc import ABC, abstractmethod

from app.models.conversation_turn import ConversationTurnRecord


class ConversationLogWriteError(Exception):
    """Raised when a conversation turn could not be persisted."""


class ConversationLogRepository(ABC):
    """Durable, append-only store of conversation turns. Implementations are replaceable."""

    @abstractmethod
    def add(self, record: ConversationTurnRecord) -> None:
        """Persist one turn.

        Raises:
            ConversationLogWriteError: if the record could not be stored.
        """
