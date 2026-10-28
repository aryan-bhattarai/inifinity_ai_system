"""Read-side models for browsing a user's past conversations.

Defines immutable dataclasses returned by the history service: ``ConversationSummary`` (one
entry of the chat list, with a derived ``title`` built from the first user message, whitespace
collapsed and truncated to ``TITLE_MAX_LENGTH`` with an ellipsis, or ``UNTITLED_CONVERSATION``
when empty), ``ConversationTurnView`` (one question/answer exchange) and ``ConversationPage``
(a page of summaries, newest first, with a ``next_before`` cursor that is ``None`` when there
are no more pages). All timestamps are timezone-aware UTC. ``ConversationOwner`` is the pair
(client id, user id) that owns conversations: every history read takes one, built from the
verified token, so a user id that exists at two clients can never see the other client's chats.
The result models carry no owner; the scoping happens in the repository and service.

Depends on:
    - ``app.models.conversation_turn``: ``TurnStatus``.

Used by:
    - ``app.repositories.conversation_history_repository`` and
      ``app.repositories.sqlserver_conversation_history_repository``: return these models.
    - ``app.services.conversation_history_service``: builds pages and returns turns.
    - ``app.api.main``: builds a ``ConversationOwner`` from the verified token for each request.
    - ``streamlit_app.py``: builds an owner with an empty client id (the demo has no client).
    - ``app.api.models``: API response models are built from them.
    - ``tests/test_conversation_history.py``.
"""

from dataclasses import dataclass
from datetime import datetime

from app.models.conversation_turn import TurnStatus

TITLE_MAX_LENGTH = 60
TITLE_ELLIPSIS = "…"
UNTITLED_CONVERSATION = "New conversation"


@dataclass(frozen=True)
class ConversationOwner:
    """Who owns a conversation: the user and the client (tenant) they belong to.

    A user id is only unique within a client, so the two always travel together.
    ``client_id`` is empty only for sessions that have no client (the legacy demo).
    """

    client_id: str
    user_id: str


@dataclass(frozen=True)
class ConversationSummary:
    """One entry in a user's chat list."""

    conversation_id: str
    first_message: str
    started_at: datetime  # timezone-aware UTC
    last_activity_at: datetime  # timezone-aware UTC
    turn_count: int

    @property
    def title(self) -> str:
        """Short display title: first message, whitespace-collapsed and truncated."""
        text = " ".join(self.first_message.split())
        if not text:
            return UNTITLED_CONVERSATION
        if len(text) <= TITLE_MAX_LENGTH:
            return text
        return text[: TITLE_MAX_LENGTH - len(TITLE_ELLIPSIS)].rstrip() + TITLE_ELLIPSIS


@dataclass(frozen=True)
class ConversationTurnView:
    """One question/answer exchange inside a conversation."""

    turn_id: int
    user_message: str
    assistant_response: str
    status: TurnStatus
    created_at: datetime  # timezone-aware UTC


@dataclass(frozen=True)
class ConversationPage:
    """A page of conversation summaries, newest first."""

    items: tuple[ConversationSummary, ...]
    next_before: datetime | None  # pass as `before` to fetch the next page; None when exhausted
