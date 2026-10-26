from pydantic import BaseModel
from typing import List
from datetime import datetime
from uuid import UUID

from app.models.conversation_history import ConversationPage, ConversationTurnView

class LoginRequest(BaseModel):
    user_id: str
    password: str = "password"  # Included for API structure, but we will accept any string for now since we trust existing DB users

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user_id: str
    full_name: str
    allowed_branches: List[str]

class ChatRequest(BaseModel):
    message: str
    conversation_id: UUID | None = None  # omit to start a new conversation

class QuickQuestionRequest(BaseModel):
    question_id: str


class ConversationSummaryResponse(BaseModel):
    conversation_id: str
    title: str
    started_at: datetime
    last_activity_at: datetime
    turn_count: int


class ConversationListResponse(BaseModel):
    items: List[ConversationSummaryResponse]
    next_before: datetime | None = None  # pass as ?before= to get the next page

    @classmethod
    def from_page(cls, page: ConversationPage) -> "ConversationListResponse":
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
    turn_id: int
    user_message: str
    assistant_response: str
    status: str
    created_at: datetime


class ConversationResponse(BaseModel):
    conversation_id: str
    turns: List[ConversationTurnResponse]

    @classmethod
    def from_turns(cls, conversation_id: str, turns: List[ConversationTurnView]) -> "ConversationResponse":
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
