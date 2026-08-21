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
