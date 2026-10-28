"""Response tagger: derive the category and response type of the answer from the route.

Agent graph node before output sanitisation. ``response_tagger_node`` maps ``route`` through
``ROUTE_TO_TAG`` (unknown routes become "Unknown") and builds ``query_tag`` with category,
response type and the classifier's ``suggested_chart`` for presenters and frontends.

State keys:
    - Reads: ``route`` (default ``balance_executor``), ``suggested_chart``.
    - Writes: ``query_tag``, ``category``, ``suggested_chart``.

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.logger.console``: ``ConsoleLogger``.

Used by:
    - ``app.agent.graph``: node ``response_tagger_node``; next node is
      ``output_sanitization_node``.
"""

from typing import Any

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")

# Map route names to simple tags for the presenter/graphing nodes
ROUTE_TO_TAG = {
    "balance_executor": {"category": "Balance & Position", "response_type": "KPI"},
    "trend_executor": {"category": "Trend Analysis", "response_type": "Time series + narrative"},
    "comparison_executor": {"category": "Comparison", "response_type": "KPI + variance"},
    "ratio_executor": {"category": "Ratio Analytics", "response_type": "KPI + trend"},
    "anomaly_executor": {
        "category": "Anomaly & Exception",
        "response_type": "Exception table + narrative",
    },
    "validation_executor": {
        "category": "Data Quality",
        "response_type": "Exception table + narrative",
    },
    "report_orchestrator": {
        "category": "Management & Reporting",
        "response_type": "Narrative + KPI table",
    },
    "conversational_node": {"category": "General", "response_type": "Narrative"},
    "scope_guard": {"category": "Out of Scope", "response_type": "Explanation"},
}


def response_tagger_node(state: AgentState) -> dict[str, Any]:
    """
    Attaches a structured classification tag to the response.
    Derives category and response_type from the route (since the classifier
    no longer outputs those fields separately).
    """
    route = state.get("route", "balance_executor")
    suggested_chart = state.get("suggested_chart", "none")

    tag_info = ROUTE_TO_TAG.get(route, {"category": "Unknown", "response_type": "Narrative"})

    query_tag = {
        "category": tag_info["category"],
        "response_type": tag_info["response_type"],
        "suggested_chart": suggested_chart,
    }

    logger.info("Response tagged", metadata=query_tag)

    return {
        "query_tag": query_tag,
        "category": tag_info["category"],
        "suggested_chart": suggested_chart,
    }
