from abc import ABC, abstractmethod
from datetime import datetime

from app.models.conversation_history import ConversationSummary, ConversationTurnView


class ConversationHistoryReadError(Exception):
    """Raised when conversation history could not be read."""


class ConversationHistoryRepository(ABC):
    """Read-only access to a user's logged conversations.

    Every method is scoped to one user; implementations must never return
    another user's rows.
    """

    @abstractmethod
    def list_conversations(
        self, user_id: str, limit: int, before: datetime | None
    ) -> list[ConversationSummary]:
        """Chat conversations (quick questions excluded), newest activity first.

        `before` (timezone-aware UTC) keeps only conversations whose last activity is older.

        Raises:
            ConversationHistoryReadError: if the read failed.
        """

    @abstractmethod
    def get_turns(self, user_id: str, conversation_id: str) -> list[ConversationTurnView]:
        """All turns of one conversation, oldest first; empty if it is not this user's.

        Raises:
            ConversationHistoryReadError: if the read failed.
        """
