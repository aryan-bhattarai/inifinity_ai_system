"""Builder of the per-turn LangGraph run config shared by every frontend.

Defines ``build_turn_config``, which produces the ``config`` dict passed to the compiled
graph: the usage callback (token and cost collection) plus a ``configurable`` mapping read by
nodes (thread id, conversation id, turn start time, usage collector and ``user_context``).
The memory thread id is derived from client id, user id, the branch-scope fingerprint and the
conversation id, so short-term memory stays isolated per client, user and scope even if a
conversation id is guessed or reused.

Depends on:
    - ``app.agent.config_keys``: names of the ``configurable`` keys.
    - ``app.memory.thread_key``: ``build_thread_id`` and ``scope_fingerprint``.
    - ``app.usage.callback``: ``UsageCallbackHandler`` registered as a callback.

Used by:
    - ``app.api.main``: builds the config for API requests.
    - ``streamlit_app.py``: builds the config for the Streamlit frontend.
    - ``tests/test_memory_isolation.py`` and ``tests/test_tenancy.py``: verify isolation.

Notes:
    - ``extra_configurable`` is merged last and can override any key; callers must not pass
      untrusted data there.
"""

from datetime import datetime, timezone
from typing import Any, Iterable

from app.agent.config_keys import (
    CONVERSATION_ID_KEY,
    THREAD_ID_KEY,
    TURN_STARTED_AT_KEY,
    USAGE_COLLECTOR_KEY,
    USER_CONTEXT_KEY,
)
from app.memory.thread_key import build_thread_id, scope_fingerprint
from app.usage.callback import UsageCallbackHandler


def build_turn_config(
    user_id: str,
    full_name: str,
    allowed_branches: Iterable[str],
    conversation_id: str,
    usage_collector: UsageCallbackHandler,
    extra_configurable: dict[str, Any] | None = None,
    *,
    client_id: str = "",
    all_branches: bool = False,
) -> dict[str, Any]:
    """Graph run config shared by every frontend.

    The memory thread id embeds the client, user and branch scope, so memory stays isolated
    per user, per client and per scope even if a conversation id is guessed or reused.
    """
    branches = list(allowed_branches)
    thread_id = build_thread_id(
        client_id, user_id, scope_fingerprint(all_branches, branches), conversation_id
    )
    return {
        "callbacks": [usage_collector],
        "configurable": {
            THREAD_ID_KEY: thread_id,
            CONVERSATION_ID_KEY: conversation_id,
            TURN_STARTED_AT_KEY: datetime.now(timezone.utc),
            USAGE_COLLECTOR_KEY: usage_collector,
            USER_CONTEXT_KEY: {
                "user_id": user_id,
                "full_name": full_name,
                "allowed_branches": branches,
                "client_id": client_id,
                "all_branches": all_branches,
            },
            **(extra_configurable or {}),
        },
    }
