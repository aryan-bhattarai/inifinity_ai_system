from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.memory.redis_memory import RedisShortTermMemory

logger = ConsoleLogger(name="LangGraph_nodes")


def save_memory_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Saves the final conversational state back to Redis."""
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    memory = RedisShortTermMemory()

    messages = state.get("messages", [])
    memory.save(thread_id, messages)

    return {}
