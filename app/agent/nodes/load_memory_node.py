"""Entry node: load short-term conversation memory and the caller's user context.

Agent graph node, first step of every turn. ``load_memory_node`` reads the thread id and
``user_context`` from ``config["configurable"]``, loads the history for that thread from
``RedisShortTermMemory`` and returns it followed by the new ``HumanMessage`` built from
``user_input``. With no thread id it runs the turn stateless (no history) rather than sharing
a memory between users, and logs a warning.

State keys:
    - Reads: ``user_input``; config keys ``thread_id`` and ``user_context``.
    - Writes: ``messages`` (history plus the new human message) and ``user_context`` (copied
      from config so tools can enforce branch access).

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.memory.redis_memory``: ``RedisShortTermMemory`` (Redis-backed history).
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``langchain_core``: ``HumanMessage`` and ``RunnableConfig``.

Used by:
    - ``app.agent.graph``: entry point node; next node is ``security_node``.
    - ``tests/test_memory_isolation.py``: checks per-thread isolation.

Notes:
    - The thread id is built by ``app.agent.turn_config`` and embeds client, user and scope.
    - User id and branch list are logged; message content is not.
"""

from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.memory.redis_memory import RedisShortTermMemory

logger = ConsoleLogger(name="LangGraph_nodes")


def load_memory_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Loads pruned history from Redis and injects user context for branch access."""

    configurable = config.get("configurable", {})
    thread_id = configurable.get("thread_id")
    user_input = state.get("user_input")

    # Extract user_context from config (injected by Streamlit or eval script)
    user_context = configurable.get("user_context")

    # Without a thread id there is no safe place to keep history: run this turn stateless
    # instead of sharing one memory between users.
    if thread_id:
        history = RedisShortTermMemory().load(thread_id)
    else:
        logger.warning("No memory thread id in config: running without conversation memory")
        history = []

    result: dict[str, Any] = {}

    # Inject history + new message into the graph in perfect order
    if user_input:
        new_msg = HumanMessage(content=user_input)
        result["messages"] = history + [new_msg]
    else:
        result["messages"] = history

    # Inject user_context into graph state for tool_execution_node to use
    if user_context:
        result["user_context"] = user_context
        logger.info(
            "User context loaded",
            metadata={
                "user_id": user_context.get("user_id"),
                "branches": user_context.get("allowed_branches"),
            },
        )

    logger.info("Memory successfully loaded from Redis.")
    return result
