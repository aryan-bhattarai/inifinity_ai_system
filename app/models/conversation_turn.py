from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from app.usage.models import LLMCallCost


QUICK_QUESTION_ROUTE_PREFIX = "quick_question"


class TurnStatus(StrEnum):
    OK = "ok"
    SECURITY_BLOCKED = "security_blocked"
    ERROR = "error"


@dataclass(frozen=True)
class ConversationTurnRecord:
    """One persisted user interaction: who asked, what happened, and what it cost."""

    conversation_id: str
    user_id: str
    user_full_name: str
    user_message: str
    assistant_response: str
    route: str
    status: TurnStatus
    created_at: datetime  # timezone-aware UTC, start of the turn
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    models_used: tuple[str, ...]
    llm_calls: tuple[LLMCallCost, ...]
    pricing_version: str

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens
