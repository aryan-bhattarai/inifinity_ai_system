"""Read-side interface for browsing a user's logged conversations.

Defines ``ConversationHistoryRepository`` with ``list_conversations`` (chat conversations,
quick questions excluded, newest activity first, optional ``before`` cursor) and ``get_turns``
(all turns of one conversation, oldest first), plus ``ConversationHistoryReadError`` raised when
a read fails. Isolation rule: every method is scoped to one ``ConversationOwner`` (client id
and user id) and implementations must never return another owner's rows; a conversation that is
not the owner's yields an empty list.

Depends on:
    - ``app.models.conversation_history``: ``ConversationOwner``, ``ConversationSummary`` and
      ``ConversationTurnView``.

Used by:
    - ``app.repositories.sqlserver_conversation_history_repository``: SQL Server implementation.
    - ``app.repositories.factory``: returns it from ``create_conversation_history_repository``.
    - ``app.services.conversation_history_service``: the service reads through it.
    - ``app.api.main``: handles ``ConversationHistoryReadError``.
    - ``tests/test_conversation_history.py``.
"""

from abc import ABC, abstractmethod
from datetime import datetime

from app.models.conversation_history import (
    ConversationOwner,
    ConversationSummary,
    ConversationTurnView,
)


class ConversationHistoryReadError(Exception):
    """Raised when conversation history could not be read."""


class ConversationHistoryRepository(ABC):
    """Read-only access to a user's logged conversations.

    Every method is scoped to one owner (client id and user id); implementations must never
    return another owner's rows.
    """

    @abstractmethod
    def list_conversations(
        self, owner: ConversationOwner, limit: int, before: datetime | None
    ) -> list[ConversationSummary]:
        """Chat conversations (quick questions excluded), newest activity first.

        `before` (timezone-aware UTC) keeps only conversations whose last activity is older.

        Raises:
            ConversationHistoryReadError: if the read failed.
        """

    @abstractmethod
    def get_turns(
        self, owner: ConversationOwner, conversation_id: str
    ) -> list[ConversationTurnView]:
        """All turns of one conversation, oldest first; empty if it is not this owner's.

        Raises:
            ConversationHistoryReadError: if the read failed.
        """
