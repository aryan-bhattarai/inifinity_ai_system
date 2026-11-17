"""Pydantic request and response bodies for the HTTP API.

Layer: API. Request models bound input size and shape before any service sees it: client id
and branch id are restricted by regex, and username, password and refresh token have maximum
lengths, and a chat message is trimmed and bounded by ``MAX_CHAT_MESSAGE_CHARS``. Secrets
(``password``, ``refresh_token``) are ``SecretStr`` so they do not appear in
reprs or logs. ``TokenResponse`` carries the access token, the single-use refresh token and
the caller's scope. The conversation response models are built from the view objects returned
by ``ConversationHistoryService`` so the API never exposes storage rows directly.

Depends on:
    - ``app.config``: ``MAX_CHAT_MESSAGE_CHARS``.
    - ``app.models.conversation_history``: ``ConversationPage`` and ``ConversationTurnView``
      converted by ``from_page`` and ``from_turns``.
    - ``pydantic``: validation and ``SecretStr``.

Used by:
    - ``app.api.main``: request bodies, ``response_model`` of the routes.
"""

from datetime import datetime
from typing import List
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, field_validator

from app.config import get_settings
from app.models.conversation_history import ConversationPage, ConversationTurnView

CLIENT_ID_PATTERN = r"^[A-Za-z0-9._-]+$"
BRANCH_ID_PATTERN = r"^[A-Za-z0-9]+$"
MAX_CLIENT_ID_LENGTH = 64
MAX_USERNAME_LENGTH = 100
MAX_PASSWORD_LENGTH = 256
MAX_BRANCH_ID_LENGTH = 10
MIN_REFRESH_TOKEN_LENGTH = 20
MAX_REFRESH_TOKEN_LENGTH = 512


class LoginRequest(BaseModel):
    """Login body: client, username, password and an optional branch to narrow the session to."""

    client_id: str = Field(min_length=1, max_length=MAX_CLIENT_ID_LENGTH, pattern=CLIENT_ID_PATTERN)
    username: str = Field(min_length=1, max_length=MAX_USERNAME_LENGTH)
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    # Optional: narrows the session to one branch the user already has rights to.
    branch_id: str | None = Field(
        default=None, max_length=MAX_BRANCH_ID_LENGTH, pattern=BRANCH_ID_PATTERN
    )


class RefreshRequest(BaseModel):
    """Body of refresh and logout: the opaque refresh token (wrapped as a secret)."""

    refresh_token: SecretStr = Field(
        min_length=MIN_REFRESH_TOKEN_LENGTH, max_length=MAX_REFRESH_TOKEN_LENGTH
    )


class TokenResponse(BaseModel):
    """Login/refresh answer: access token, new single-use refresh token and the caller's scope."""

    access_token: str
    token_type: str
    expires_in: int
    refresh_token: str  # single use: every renewal returns a new one
    refresh_expires_in: int
    client_id: str
    user_id: str
    full_name: str
    scope: str  # "ALL" (every branch of the client) or "BRANCHES"
    allowed_branches: List[str]  # empty when scope is "ALL"


class ChatRequest(BaseModel):
    """Chat message plus an optional conversation id; the client and user never come from here.

    The message is trimmed and must be non-empty and at most ``MAX_CHAT_MESSAGE_CHARS`` long, so
    nothing empty or oversized ever reaches the Guard or the model.
    """

    message: str
    conversation_id: UUID | None = None  # omit to start a new conversation

    @field_validator("message")
    @classmethod
    def _bounded_message(cls, message: str) -> str:
        """Trimmed message; empty or longer than the configured limit is refused (HTTP 422)."""
        message = message.strip()
        if not message:
            raise ValueError("The message is empty.")
        limit = get_settings().MAX_CHAT_MESSAGE_CHARS
        if len(message) > limit:
            raise ValueError(f"The message is longer than {limit} characters.")
        return message


class QuickQuestionRequest(BaseModel):
    """Body of a quick-question call: the id of one of the fixed questions."""

    question_id: str


class ConversationSummaryResponse(BaseModel):
    """One row of the conversation list: id, title, activity times and turn count."""

    conversation_id: str
    title: str
    started_at: datetime
    last_activity_at: datetime
    turn_count: int


class ConversationListResponse(BaseModel):
    """A page of the caller's conversations with a cursor for the next page."""

    items: List[ConversationSummaryResponse]
    next_before: datetime | None = None  # pass as ?before= to get the next page

    @classmethod
    def from_page(cls, page: ConversationPage) -> "ConversationListResponse":
        """Builds the response from a ``ConversationPage`` returned by the history service."""
        return cls(
            items=[
                ConversationSummaryResponse(
                    conversation_id=item.conversation_id,
                    title=item.title,
                    started_at=item.started_at,
                    last_activity_at=item.last_activity_at,
                    turn_count=item.turn_count,
                )
                for item in page.items
            ],
            next_before=page.next_before,
        )


class ConversationTurnResponse(BaseModel):
    """One question and answer of a stored conversation."""

    turn_id: int
    user_message: str
    assistant_response: str
    status: str
    created_at: datetime


class ConversationResponse(BaseModel):
    """All turns of one conversation, oldest first."""

    conversation_id: str
    turns: List[ConversationTurnResponse]

    @classmethod
    def from_turns(
        cls, conversation_id: str, turns: List[ConversationTurnView]
    ) -> "ConversationResponse":
        """Builds the response from the turn views of one conversation."""
        return cls(
            conversation_id=conversation_id,
            turns=[
                ConversationTurnResponse(
                    turn_id=turn.turn_id,
                    user_message=turn.user_message,
                    assistant_response=turn.assistant_response,
                    status=turn.status.value,
                    created_at=turn.created_at,
                )
                for turn in turns
            ],
        )
