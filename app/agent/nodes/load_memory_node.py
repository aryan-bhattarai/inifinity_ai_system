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
    thread_id = configurable.get("thread_id", "default")
    user_input = state.get("user_input")

    # Extract user_context from config (injected by Streamlit or eval script)
    user_context = configurable.get("user_context")

    memory = RedisShortTermMemory()
    history = memory.load(thread_id)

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

