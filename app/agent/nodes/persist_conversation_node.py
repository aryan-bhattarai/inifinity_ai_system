"""Conversation audit logging: append one record per turn to the conversation log.

Agent graph node after output handling. ``create_persist_conversation_node`` returns the node
closure bound to a ``ConversationLogRepository`` (may be None, which disables logging) and a
``CostCalculator``. The node builds a ``ConversationTurnRecord`` with user, message,
response, route, status, latency, token counts, cost and models used, and calls
``repository.add``. Status is ``SECURITY_BLOCKED`` on a security violation, ``ERROR`` when
the retry budget was hit, otherwise ``OK``. Input blocked by the security gate is replaced by
a placeholder, because it was never sanitised and must not be stored raw. Persistence
failures are logged and never reach the user.

State keys:
    - Reads: ``messages``, ``final_output``, ``route``, ``security_violation``,
      ``tool_retries``, ``user_context`` (user id, display name, client id); config keys for
      conversation id, turn start time, usage collector and user context fallback.
    - Writes: nothing (returns an empty update).

Depends on:
    - ``app.agent.config_keys``: config key names.
    - ``app.agent.state``: ``AgentState``.
    - ``app.config``: ``MAX_TOOL_RETRIES``.
    - ``app.models.conversation_turn``: ``ConversationTurnRecord`` and ``TurnStatus``.
    - ``app.repositories.conversation_repository``: repository interface and write error.
    - ``app.usage.pricing``: ``CostCalculator`` for tokens and cost.
    - ``app.logger``: structured logger interface and console implementation.

Used by:
    - ``app.agent.graph``: node ``persist_conversation_node``; next node is
      ``save_memory_node``.
    - ``tests/test_conversation_log.py``: tests record building and failure handling.

Notes:
    - An input violation is inferred from an empty ``route`` (set only after classification).
    - Any exception while persisting is caught so auditing cannot break the response.
"""

import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig

from app.agent.config_keys import (
    CONVERSATION_ID_KEY,
    TURN_STARTED_AT_KEY,
    USAGE_COLLECTOR_KEY,
    USER_CONTEXT_KEY,
)
from app.agent.state import AgentState
from app.config import get_settings
from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.models.conversation_turn import ConversationTurnRecord, TurnStatus
from app.repositories.conversation_repository import (
    ConversationLogRepository,
    ConversationLogWriteError,
)
from app.usage.pricing import CostCalculator

BLOCKED_MESSAGE_PLACEHOLDER = "[withheld: blocked by input security policy]"
MILLISECONDS_PER_SECOND = 1000

PersistNode = Callable[[AgentState, RunnableConfig], dict[str, Any]]


def _last_human_text(messages: list[BaseMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return message.content if isinstance(message.content, str) else str(message.content)
    return ""


def _resolve_status(state: AgentState) -> TurnStatus:
    if state.get("security_violation"):
        return TurnStatus.SECURITY_BLOCKED
    # Same condition route_from_validator uses to enter graceful_fallback_node.
    if state.get("tool_retries", 0) >= get_settings().MAX_TOOL_RETRIES:
        return TurnStatus.ERROR
    return TurnStatus.OK


def _resolve_user_message(state: AgentState, status: TurnStatus) -> str:
    """Input blocked by the security gate is never stored raw; it was not sanitized."""
    if status is TurnStatus.SECURITY_BLOCKED and _is_input_violation(state):
        return BLOCKED_MESSAGE_PLACEHOLDER
    return _last_human_text(list(state.get("messages", [])))


def _is_input_violation(state: AgentState) -> bool:
    # Input violations route security_node -> security_fallback_node before any LLM call.
    return not state.get("route")


def create_persist_conversation_node(
    repository: ConversationLogRepository | None,
    cost_calculator: CostCalculator,
    logger: Logger | None = None,
) -> PersistNode:
    """Builds the node that appends one record per turn to the conversation log.

    A failure to persist is logged and never propagates to the user's response.
    """
    log = logger or ConsoleLogger("LangGraph_nodes")

    def persist_conversation_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        """Append this turn to the log; log and swallow any failure."""
        if repository is None:
            return {}
        try:
            repository.add(_build_record(state, config, cost_calculator))
        except ConversationLogWriteError as exc:
            log.error("Conversation turn not persisted", metadata={"error": str(exc)})
        except Exception as exc:  # never let auditing break the response
            log.error("Unexpected error persisting conversation", metadata={"error": str(exc)})
        return {}

    return persist_conversation_node


def _build_record(
    state: AgentState, config: RunnableConfig, cost_calculator: CostCalculator
) -> ConversationTurnRecord:
    """Assemble the ``ConversationTurnRecord`` for the finished turn from state and config."""
    configurable = config.get("configurable", {})
    user_context = state.get("user_context") or configurable.get(USER_CONTEXT_KEY, {})
    collector = configurable.get(USAGE_COLLECTOR_KEY)
    turn_cost = cost_calculator.calculate(collector.calls if collector else ())

    now = datetime.now(timezone.utc)
    started_at = configurable.get(TURN_STARTED_AT_KEY, now)
    status = _resolve_status(state)

    return ConversationTurnRecord(
        conversation_id=configurable.get(CONVERSATION_ID_KEY) or str(uuid.uuid4()),
        client_id=str(user_context.get("client_id", "")),
        user_id=str(user_context.get("user_id", "")),
        user_full_name=str(user_context.get("full_name", "")),
        user_message=_resolve_user_message(state, status),
        assistant_response=state.get("final_output", ""),
        route=state.get("route", ""),
        status=status,
        created_at=started_at,
        latency_ms=int((now - started_at).total_seconds() * MILLISECONDS_PER_SECOND),
        input_tokens=turn_cost.input_tokens,
        output_tokens=turn_cost.output_tokens,
        cost_usd=turn_cost.total_cost_usd,
        models_used=turn_cost.models_used,
        llm_calls=turn_cost.calls,
        pricing_version=turn_cost.pricing_version,
    )
