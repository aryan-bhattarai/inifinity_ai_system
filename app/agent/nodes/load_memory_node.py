from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.memory.redis_memory import RedisShortTermMemory

logger = ConsoleLogger(name="LangGraph_nodes")


def load_memory_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Loads pruned history from Redis and appends the new user input."""

    thread_id = config.get("configurable", {}).get(
        "thread_id", "default"
    )  # Passed during invocation
    user_input = state.get("user_input")

    memory = RedisShortTermMemory()
    history = memory.load(thread_id)

    # Inject history + new message into the graph in perfect order
    if user_input:
        new_msg = HumanMessage(content=user_input)
        logger.info("Memory Successfully loaded from redis.")
        return {"messages": history + [new_msg]}

    return {"messages": history}
