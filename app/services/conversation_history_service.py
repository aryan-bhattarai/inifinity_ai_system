"""Frontend-agnostic use cases for browsing a user's past chats.

``ConversationHistoryService`` lists a user's conversations with cursor paging (page size
clamped to 1..``MAX_PAGE_SIZE``, one extra row fetched to know whether another page exists) and
returns the turns of one conversation. The conversation id is validated as a UUID and
normalized; a conversation that is missing or belongs to someone else raises
``ConversationNotFoundError`` (the same outcome in both cases, so ownership is not revealed).

Isolation rule: the caller must pass the authenticated ``ConversationOwner`` (client id and
user id from the verified token or session), never a value taken from the request payload, so a
user can only see their own chats and never those of a same-numbered user at another client. The
service adds no filter of its own; it relies on the repository's owner scoping.

Depends on:
    - ``app.models.conversation_history``: ``ConversationOwner``, ``ConversationPage`` and
      ``ConversationTurnView``.
    - ``app.repositories.conversation_history_repository``: the read repository interface.

Used by:
    - ``app.api.main``: history endpoints.
    - ``streamlit_app.py``: chat history sidebar of the demo UI.
    - ``tests/test_conversation_history.py``.
"""

from datetime import datetime
from uuid import UUID

from app.models.conversation_history import (
    ConversationOwner,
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

    The caller supplies the authenticated owner (client id and user id from the token or
    session); it is never taken from request payloads, so a user only ever sees their own chats.
    """

    def __init__(self, repository: ConversationHistoryRepository) -> None:
        self._repository = repository

    def list_conversations(
        self,
        owner: ConversationOwner,
        limit: int = DEFAULT_PAGE_SIZE,
        before: datetime | None = None,
    ) -> ConversationPage:
        """Return one page of the user's conversations, newest activity first.

        Args:
            owner: Authenticated client id and user id.
            limit: Requested page size, clamped to 1..MAX_PAGE_SIZE.
            before: Cursor from a previous page (``next_before``), timezone-aware UTC.
        """
        page_size = max(1, min(limit, MAX_PAGE_SIZE))
        # Fetch one extra row to know whether another page exists.
        rows = self._repository.list_conversations(owner, page_size + 1, before)
        items = tuple(rows[:page_size])
        has_more = len(rows) > page_size
        return ConversationPage(
            items=items,
            next_before=items[-1].last_activity_at if has_more else None,
        )

    def get_conversation(
        self, owner: ConversationOwner, conversation_id: str | UUID
    ) -> list[ConversationTurnView]:
        """Return all turns of one of the user's conversations, oldest first.

        Raises:
            ValueError: if ``conversation_id`` is not a valid UUID.
            ConversationNotFoundError: if it has no turns for this user.
        """
        normalized_id = str(UUID(str(conversation_id)))  # raises ValueError if malformed
        turns = self._repository.get_turns(owner, normalized_id)
        if not turns:
            raise ConversationNotFoundError(normalized_id)
        return turns
