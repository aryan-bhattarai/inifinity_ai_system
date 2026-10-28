"""Output security gate: validate and sanitise the final answer before it leaves the graph.

Agent graph node after ``response_tagger_node``. ``output_sanitization_node`` finds the last
``AIMessage`` and the last human prompt, runs the answer through ``OutputValidator`` (LLM
Guard, with the prompt for consistency checks), replaces the message content with the
sanitised text and sets ``final_output``. If the validator raises ``ValueError`` it sets
``security_violation = OUTPUT_VIOLATION`` so the graph routes to ``security_fallback_node``
and the unsafe text is not returned. Empty results leave ``final_output`` empty.

State keys:
    - Reads: ``messages``.
    - Writes: ``final_output``, or ``security_violation`` on an output violation. The last
      ``AIMessage`` is mutated in place.

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.validator.llm_output_validator``: ``OutputValidator``.
    - ``app.security.models``: ``ViolationType``.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``langchain_core``: message types.

Used by:
    - ``app.agent.graph``: node ``output_sanitization_node``; ``check_output_security``
      routes on its result.
    - ``scripts/test_sec.py``: manual check of the node.

Notes:
    - Only ``ValueError`` is turned into a violation; other validator errors propagate.
"""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.security.models import ViolationType
from app.validator.llm_output_validator import OutputValidator

logger = ConsoleLogger(name="LangGraph_nodes")


def output_sanitization_node(state: AgentState) -> dict[str, Any]:
    """
    Final exit node. Validates and sanitizes the final text output via LLM Guard.
    """
    messages = state.get("messages", [])
    original_messages = state.get("messages", [])

    if not messages:
        return {"final_output": ""}

    # Find the last AIMessage (the presenter's text), ignoring any trailing ToolMessages
    last_msg = None
    for m in reversed(messages):
        if isinstance(m, AIMessage):
            last_msg = m
            break

    if not last_msg:
        return {"final_output": ""}

    # Find original prompt for factual consistency check
    last_human_prompt = ""
    for m in reversed(original_messages):
        if isinstance(m, HumanMessage) and hasattr(m, "content"):
            last_human_prompt = m.content if isinstance(m.content, str) else str(m.content)
            break

    if hasattr(last_msg, "content") and isinstance(last_msg.content, str) and last_msg.content:
        validator = OutputValidator()
        try:
            clean_text = validator.sanitizeOutput(last_msg.content, prompt=last_human_prompt)
            last_msg.content = clean_text
            return {"final_output": clean_text}
        except ValueError:
            return {"security_violation": ViolationType.OUTPUT_VIOLATION}

    return {"final_output": last_msg.content}
