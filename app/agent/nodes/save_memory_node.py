"""Final node: persist the conversation messages back to short-term memory.

Agent graph node that runs after ``persist_conversation_node`` and then ends the graph.
``save_memory_node`` stores the full ``messages`` list for the thread in
``RedisShortTermMemory``. With no thread id in the config nothing is saved, so unscoped turns
never leak into a shared memory.

State keys:
    - Reads: ``messages``; config key ``thread_id``.
    - Writes: nothing (returns an empty update).

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.memory.redis_memory``: ``RedisShortTermMemory`` (Redis-backed history).
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``langchain_core``: ``RunnableConfig``.

Used by:
    - ``app.agent.graph``: node ``save_memory_node``, followed by END.
    - ``tests/test_memory_isolation.py``: checks per-thread isolation.
"""

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.memory.redis_memory import RedisShortTermMemory

logger = ConsoleLogger(name="LangGraph_nodes")


def save_memory_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Saves the final conversational state back to Redis."""
    thread_id = config.get("configurable", {}).get("thread_id")
    if not thread_id:
        logger.warning("No memory thread id in config: conversation memory not saved")
        return {}

    messages = state.get("messages", [])
    RedisShortTermMemory().save(thread_id, messages)

    return {}
