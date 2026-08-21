from typing import Any

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")


def semantic_cache_node(state: AgentState) -> dict[str, Any]:
    """
    (Future Feature)
    Checks Redis for exact query matches to bypass LLM.
    """
    return {}
