from typing import Any

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")


def graceful_fallback_node(state: AgentState) -> dict[str, Any]:
    """
    Catches excessive tool retries or complete failures.
    """
    error_msg = "I'm sorry, I encountered a technical issue while fetching that data. Please try again."
    return {"final_output": error_msg}
