"""Input security gate: scan and sanitise the user prompt before any LLM call.

Agent graph node, second step after memory load. ``security_node`` takes the last message
when it is a string ``HumanMessage``, runs it through ``SecurityPipeline`` (LLM Guard) and
replaces the message content in place with the sanitised text. If the pipeline raises
``SecurityViolationException`` it returns ``security_violation = INPUT_VIOLATION`` so the
graph routes to ``security_fallback_node``; the offending text is not forwarded to any LLM.

State keys:
    - Reads: ``messages`` (last message).
    - Writes: ``security_violation`` on a violation; otherwise an empty update (the message
      content is mutated in place).

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.security.pipeline``: ``SecurityPipeline`` input scanning.
    - ``app.security.models``: ``SecurityViolationException`` and ``ViolationType``.
    - ``app.logger.console``: ``ConsoleLogger``.

Used by:
    - ``app.agent.graph``: node ``security_node``; ``check_security`` routes on its result.
    - ``tests/test_graph_async_sync.py``: patches ``SecurityPipeline``.

Notes:
    - Any fail-open or fail-closed behaviour of the guard is decided inside
      ``SecurityPipeline``, not here.
    - Non-string or non-human last messages are skipped without scanning.
"""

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
