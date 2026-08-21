from typing import Any

from langchain_core.messages import HumanMessage

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.security.models import SecurityViolationException, ViolationType
from app.security.pipeline import SecurityPipeline

logger = ConsoleLogger(name="LangGraph_nodes")


def security_node(state: AgentState) -> dict[str, Any]:
    """
    Input security gateway. Scans the raw user prompt via LLM Guard.
    """

    messages = state.get("messages", [])
    if messages:
        last_msg = messages[-1]
        if (
            isinstance(last_msg, HumanMessage)
            and hasattr(last_msg, "content")
            and isinstance(last_msg.content, str)
        ):
            pipeline = SecurityPipeline()
            try:
                result = pipeline.process(last_msg.content)
                last_msg.content = result.sanitized_input
            except SecurityViolationException:
                # Flag the state so the graph routes to security_fallback_node
                return {"security_violation": ViolationType.INPUT_VIOLATION}

    return {}
