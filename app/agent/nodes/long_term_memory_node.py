from typing import Any

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")


def long_term_memory_node(state: AgentState) -> dict[str, Any]:
    """
    (Future Feature)
    Extracts and saves permanent user preferences to Vector DB.
    """
    return {}
