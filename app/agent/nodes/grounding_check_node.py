"""Grounding check: an executor's answer is released only if data was fetched for the question.

Agent graph node between every data executor and ``response_tagger_node``. Executors are already
made to call a tool until the question has data evidence (``app.agent.executor_call``); this node
is the independent last check, so an answer written from memory (a model or provider that ignores
the required tool call) never reaches the user. ``route_from_grounding`` sends a grounded answer
on to ``response_tagger_node`` and an ungrounded one to ``graceful_fallback_node``.

It also lists the figures of a grounded answer that match no number in this turn's data
(``unverified_figures``) for review in the trace. That list does not block the answer: a figure
the model computed correctly (a sum, a difference) is listed as well.

State keys:
    - Reads: ``messages``, ``route``.
    - Writes: ``answer_grounded``, ``unverified_figures``.

Depends on:
    - ``app.agent.grounding``: ``has_data_evidence``, ``unverified_figures``.
    - ``app.agent.state``: ``AgentState``.
    - ``app.logger.console``: ``ConsoleLogger`` (route and counts only, never the answer).

Used by:
    - ``app.agent.graph``: node ``grounding_check_node`` and edge ``route_from_grounding``.
    - ``tests/test_grounding.py``.
"""

from typing import Any

from app.agent.grounding import has_data_evidence, unverified_figures
from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")

GROUNDED_NEXT = "response_tagger_node"
UNGROUNDED_NEXT = "graceful_fallback_node"


def grounding_check_node(state: AgentState) -> dict[str, Any]:
    """Records whether the latest answer is backed by data fetched for this question."""
    messages = state.get("messages", [])
    route = state.get("route", "")
    if not has_data_evidence(messages):
        logger.warning(
            "Answer withheld: no data was fetched for this question", metadata={"route": route}
        )
        return {"answer_grounded": False, "unverified_figures": []}

    answer = str(messages[-1].content) if messages else ""
    figures = list(unverified_figures(answer, messages))
    if figures:
        logger.info(
            "Answer has figures not found in this turn's data",
            metadata={"route": route, "count": len(figures)},
        )
    return {"answer_grounded": True, "unverified_figures": figures}


def route_from_grounding(state: AgentState) -> str:
    """A grounded answer goes on to be tagged; any other ends with the fixed apology."""
    return GROUNDED_NEXT if state.get("answer_grounded") else UNGROUNDED_NEXT
