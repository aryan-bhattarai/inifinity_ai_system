from datetime import datetime, timezone
from typing import Any, Iterable

from app.agent.config_keys import (
    CONVERSATION_ID_KEY,
    THREAD_ID_KEY,
    TURN_STARTED_AT_KEY,
    USAGE_COLLECTOR_KEY,
    USER_CONTEXT_KEY,
)
from app.usage.callback import UsageCallbackHandler


def build_turn_config(
    user_id: str,
    full_name: str,
    allowed_branches: Iterable[str],
    conversation_id: str,
    usage_collector: UsageCallbackHandler,
    extra_configurable: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Graph run config shared by every frontend.

    The thread id embeds the user id, so memory and logs stay isolated per user
    even if a conversation id is guessed or reused.
    """
    return {
        "callbacks": [usage_collector],
        "configurable": {
            THREAD_ID_KEY: f"user_{user_id}:{conversation_id}",
            CONVERSATION_ID_KEY: conversation_id,
            TURN_STARTED_AT_KEY: datetime.now(timezone.utc),
            USAGE_COLLECTOR_KEY: usage_collector,
            USER_CONTEXT_KEY: {
                "user_id": user_id,
                "full_name": full_name,
                "allowed_branches": list(allowed_branches),
            },
            **(extra_configurable or {}),
        },
    }
