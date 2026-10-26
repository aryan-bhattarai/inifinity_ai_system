from datetime import datetime
from uuid import UUID

from app.models.conversation_history import (
    ConversationPage,
    ConversationTurnView,
)
from app.repositories.conversation_history_repository import (
    ConversationHistoryRepository,
)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50


class ConversationNotFoundError(Exception):
    """The conversation does not exist for this user (or is not theirs)."""


class ConversationHistoryService:
    """Frontend-agnostic use cases for browsing a user's past chats.

    The caller supplies the authenticated user id (JWT subject, session user, ...);
    it is never taken from request payloads, so a user can only ever see their own chats.
    """

    def __init__(self, repository: ConversationHistoryRepository) -> None:
        self._repository = repository

    def list_conversations(
        self,
        user_id: str,
        limit: int = DEFAULT_PAGE_SIZE,
        before: datetime | None = None,
    ) -> ConversationPage:
        page_size = max(1, min(limit, MAX_PAGE_SIZE))
        # Fetch one extra row to know whether another page exists.
        rows = self._repository.list_conversations(user_id, page_size + 1, before)
        items = tuple(rows[:page_size])
        has_more = len(rows) > page_size
        return ConversationPage(
            items=items,
            next_before=items[-1].last_activity_at if has_more else None,
        )

    def get_conversation(
        self, user_id: str, conversation_id: str | UUID
    ) -> list[ConversationTurnView]:
        normalized_id = str(UUID(str(conversation_id)))  # raises ValueError if malformed
        turns = self._repository.get_turns(user_id, normalized_id)
        if not turns:
            raise ConversationNotFoundError(normalized_id)
        return turns
