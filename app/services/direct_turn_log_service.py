import uuid
from datetime import datetime, timezone
from decimal import Decimal

from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.models.conversation_turn import ConversationTurnRecord, TurnStatus
from app.repositories.conversation_repository import (
    ConversationLogRepository,
    ConversationLogWriteError,
)

MILLISECONDS_PER_SECOND = 1000
NO_PRICING_VERSION = "n/a"
QUICK_QUESTION_ROUTE_PREFIX = "quick_question"
UNSANITIZED_MESSAGE_PLACEHOLDER = "[withheld: request failed before input sanitization]"
FAILED_RESPONSE = "[request failed before a response was produced]"


class DirectTurnLogService:
    """Logs turns that never reach the persistence node of the graph.

    Covers quick questions (answered by fixed SQL, no LLM, so zero tokens and cost)
    and requests that failed before the graph finished. Never raises.
    """

    def __init__(
        self, repository: ConversationLogRepository | None, logger: Logger | None = None
    ) -> None:
        self._repository = repository
        self._logger = logger or ConsoleLogger("DIRECT_TURN_LOG")

    def log_quick_question(
        self,
        user_id: str,
        user_full_name: str,
        question_text: str,
        response: str,
        started_at: datetime,
        route_suffix: str,
        status: TurnStatus = TurnStatus.OK,
    ) -> None:
        self._write(
            user_id, user_full_name, question_text, response, started_at,
            f"{QUICK_QUESTION_ROUTE_PREFIX}:{route_suffix}", status,
        )

    def log_failed_turn(
        self,
        user_id: str,
        user_full_name: str,
        started_at: datetime,
        conversation_id: str,
    ) -> None:
        """The raw message is not stored: the graph failed, so it may not have been sanitized."""
        self._write(
            user_id, user_full_name, UNSANITIZED_MESSAGE_PLACEHOLDER, FAILED_RESPONSE,
            started_at, "", TurnStatus.ERROR, conversation_id,
        )

    def _write(
        self,
        user_id: str,
        user_full_name: str,
        user_message: str,
        response: str,
        started_at: datetime,
        route: str,
        status: TurnStatus,
        conversation_id: str | None = None,
    ) -> None:
        if self._repository is None:
            return
        now = datetime.now(timezone.utc)
        record = ConversationTurnRecord(
            conversation_id=conversation_id or str(uuid.uuid4()),
            user_id=user_id,
            user_full_name=user_full_name,
            user_message=user_message,
            assistant_response=response,
            route=route,
            status=status,
            created_at=started_at,
            latency_ms=int((now - started_at).total_seconds() * MILLISECONDS_PER_SECOND),
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal(0),
            models_used=(),
            llm_calls=(),
            pricing_version=NO_PRICING_VERSION,
        )
        try:
            self._repository.add(record)
        except ConversationLogWriteError as exc:
            self._logger.error("Direct turn not persisted", metadata={"error": str(exc)})
