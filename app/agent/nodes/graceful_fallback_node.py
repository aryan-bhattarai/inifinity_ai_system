"""Graceful fallback: generic apology when tool retries are exhausted.

Agent graph node reached from ``route_from_validator`` when ``tool_retries`` reaches
``MAX_TOOL_RETRIES``, or from ``check_executor_tools`` when an executor still asks for tools
after ``MAX_TOTAL_TOOL_CALLS`` rounds. ``graceful_fallback_node`` sets a fixed, non-technical apology as
``final_output`` and leaks no error detail to the user.

State keys:
    - Reads: nothing.
    - Writes: ``final_output``.

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.logger.console``: ``ConsoleLogger``.

Used by:
    - ``app.agent.graph``: node ``graceful_fallback_node``; next node is
      ``persist_conversation_node``.

Notes:
    - It does not append an ``AIMessage``, so short-term memory will not contain the apology.
    - This path skips ``output_sanitization_node``; the text is a constant.
"""

from typing import Any

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")


def graceful_fallback_node(state: AgentState) -> dict[str, Any]:
    """
    Catches excessive tool retries or complete failures.
    """
    error_msg = (
        "I'm sorry, I encountered a technical issue while fetching that data. Please try again."
    )
    return {"final_output": error_msg}
