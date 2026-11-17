"""Shared state schema of the COPOMIS analytical agent graph.

Defines ``AgentState``, the ``TypedDict`` that every graph node receives and partially
returns. LangGraph merges each node's returned dict into this state. ``messages`` uses the
``operator.add`` reducer, so nodes append messages instead of replacing the list; all other
keys are overwritten by the last writer.

Key groups: conversation (``messages``, ``user_input``), classification (``intent``,
``category``, ``subcategory``, ``route``, ``required_metrics``, ``time_dimension``,
``is_answerable``, ``suggested_chart``, ``chart_base64``), execution budget
(``tool_retries``, ``total_tool_calls``), grounding (``answer_grounded``,
``unverified_figures``), output (``query_tag``, ``final_output``,
``security_violation``) and tenancy (``user_context`` with user id, name and allowed
branches, used by tools for branch access control).

Depends on:
    - ``langchain_core``: ``BaseMessage`` for the message list type.

Used by:
    - ``app.agent.graph`` and every module in ``app.agent.nodes``: typing of node functions.
    - ``app.agent``: re-exported from the package.
    - ``scripts/test_sec.py``: builds a state for a manual security check.

Notes:
    - Several declared keys (``intent``, ``subcategory``, ``required_metrics``,
      ``time_dimension``, ``chart_base64``) are not written by any current node.
"""

import operator
from collections.abc import Sequence
from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage


class AgentState(TypedDict):
    """State for the COPOMIS analytical agent graph."""

    messages: Annotated[Sequence[BaseMessage], operator.add]
    user_input: str

    intent: str
    category: str
    subcategory: str
    route: str
    required_metrics: list[str]
    time_dimension: str
    is_answerable: bool
    suggested_chart: str
    chart_base64: str

    tool_retries: int
    total_tool_calls: int
    answer_grounded: bool  # data was fetched for this question (grounding_check_node)
    unverified_figures: list[str]  # answer figures not found in this turn's data (review only)
    query_tag: dict[str, Any]
    final_output: str
    security_violation: str

    # Branch access control - injected at graph entry, used by all tools
    user_context: dict[str, Any]  # {user_id, full_name, allowed_branches}
