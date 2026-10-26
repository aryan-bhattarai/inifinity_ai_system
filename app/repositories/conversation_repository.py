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
