from dataclasses import dataclass
from datetime import datetime

from app.models.conversation_turn import TurnStatus

TITLE_MAX_LENGTH = 60
TITLE_ELLIPSIS = "…"
UNTITLED_CONVERSATION = "New conversation"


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
