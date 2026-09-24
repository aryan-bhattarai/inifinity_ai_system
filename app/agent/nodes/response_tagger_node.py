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
    "anomaly_executor": {"category": "Anomaly & Exception", "response_type": "Exception table + narrative"},
    "validation_executor": {"category": "Data Quality", "response_type": "Exception table + narrative"},
    "report_orchestrator": {"category": "Management & Reporting", "response_type": "Narrative + KPI table"},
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

    return {"query_tag": query_tag, "category": tag_info["category"], "suggested_chart": suggested_chart}
