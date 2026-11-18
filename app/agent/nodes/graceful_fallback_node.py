"""Graceful fallback: generic apology when tool retries are exhausted.

Agent graph node reached from ``route_from_validator`` when ``tool_retries`` reaches
``MAX_TOOL_RETRIES``, or from ``check_executor_tools`` when an executor still asks for tools
after ``MAX_TOTAL_TOOL_CALLS`` rounds. ``graceful_fallback_node`` sets a fixed, non-technical apology as
``final_output`` and leaks no error detail to the user.

It is also reached from ``route_from_grounding`` when an answer was withheld because no data was
fetched for the question; the text then says that no data was found.

State keys:
    - Reads: ``answer_grounded``, ``messages`` (a turn whose lookups only found nothing, e.g. an
      unknown month or a date without data, also gets the no-data reply).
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

from app.agent.grounding import found_no_data
from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")


TECHNICAL_ISSUE_REPLY = (
    "I'm sorry, I encountered a technical issue while fetching that data. Please try again."
)
NO_DATA_REPLY = (
    "I could not find data in the database for that question, so I will not guess an answer. "
    "Please check the dates, branch or names in it, or ask it another way."
)


def graceful_fallback_node(state: AgentState) -> dict[str, Any]:
    """The apology for a turn without an answer.

    When the grounding check withheld the answer (``answer_grounded`` is False) nothing broke:
    no data was found for the question, so the user is told that, not that something failed.
    """
    if state.get("answer_grounded") is False or found_no_data(state.get("messages", [])):
        return {"final_output": NO_DATA_REPLY}
    return {"final_output": TECHNICAL_ISSUE_REPLY}
