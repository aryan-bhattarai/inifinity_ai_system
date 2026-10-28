"""Model of one persisted conversation turn, with its status and cost data.

Defines ``TurnStatus`` (``ok``, ``security_blocked``, ``error``), ``ConversationTurnRecord``
(an immutable record of who asked, what was answered, the route taken, latency, token counts,
cost in USD, models used and the per-call LLM cost breakdown) and the constant
``QUICK_QUESTION_ROUTE_PREFIX`` that marks routes served by fixed SQL without an LLM.
``created_at`` is timezone-aware UTC and marks the start of the turn. Every record carries
the ``client_id`` (tenant) of its user, required so that a caller can never forget it; an empty
string means a session without a client (the legacy demo). Rows are owned by the pair
(client id, user id), never by the user id alone.

Depends on:
    - ``app.usage.models``: ``LLMCallCost`` for the per-call cost breakdown.

Used by:
    - ``app.agent.nodes.persist_conversation_node``: builds records for graph turns.
    - ``app.services.direct_turn_log_service``: builds records for quick questions and failures.
    - ``app.repositories.conversation_repository`` and
      ``app.repositories.sqlserver_conversation_repository``: persist records.
    - ``app.repositories.sqlserver_conversation_history_repository`` and
      ``app.models.conversation_history``: use ``TurnStatus`` and the route prefix.
    - ``app.api.main``: uses ``TurnStatus``.
    - ``tests/test_conversation_log.py``, ``tests/test_conversation_history.py``.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from app.usage.models import LLMCallCost

QUICK_QUESTION_ROUTE_PREFIX = "quick_question"


class TurnStatus(StrEnum):
    """Outcome of a turn: answered, blocked by the security pipeline, or failed."""

    OK = "ok"
    SECURITY_BLOCKED = "security_blocked"
    ERROR = "error"


@dataclass(frozen=True)
class ConversationTurnRecord:
    """One persisted user interaction: who asked, what happened, and what it cost."""

    conversation_id: str
    client_id: str  # tenant of the user; "" only for sessions that have no client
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
        """Input plus output tokens of the turn."""
        return self.input_tokens + self.output_tokens
