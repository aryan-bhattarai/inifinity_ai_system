"""Fixed refusal responses when the input or output security gate blocks a turn.

Agent graph node reached from ``security_node`` (input violation) or
``output_sanitization_node`` (output violation). ``security_fallback_node`` selects a
hardcoded, polite message by ``ViolationType``, so no model-generated or blocked content is
ever returned.

State keys:
    - Reads: ``security_violation``.
    - Writes: ``final_output`` and ``messages`` (appends an ``AIMessage`` with the same text).

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.security.models``: ``ViolationType``.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``langchain_core``: ``AIMessage``.

Used by:
    - ``app.agent.graph``: node ``security_fallback_node``; next node is
      ``persist_conversation_node``.
"""

from typing import Any

from langchain_core.messages import AIMessage

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.security.models import ViolationType

logger = ConsoleLogger(name="LangGraph_nodes")


def security_fallback_node(state: AgentState) -> dict[str, Any]:
    """
    Returns hardcoded, polite refusal messages when LLM Guard blocks input or output.
    """
    violation_type = state.get("security_violation")

    if violation_type == ViolationType.INPUT_VIOLATION:
        msg = "I'm sorry, but I cannot process this request due to enterprise security guidelines or topic restrictions."
    elif violation_type == ViolationType.OUTPUT_VIOLATION:
        msg = "I apologize, but I am unable to display the results for this query to ensure data safety and compliance."
    else:
        msg = "I cannot fulfill this request."

    return {"final_output": msg, "messages": [AIMessage(content=msg)]}
