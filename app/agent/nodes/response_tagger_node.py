from typing import Any

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")


def response_tagger_node(state: AgentState) -> dict[str, Any]:
    """
    Attaches a structured classification tag to the response.
    Derives tag from intent classifier output + execution characteristics.
    """
    category = state.get("category", "Unknown")
    subcategory = state.get("subcategory", "Unknown")
    intent = state.get("intent", "Unknown")

    # Determine complexity
    complexity = _determine_complexity(state)

    # Determine response type
    response_type = _determine_response_type(intent, subcategory)

    # Determine suggested chart
    suggested_chart = _determine_chart_type(intent, subcategory, category)

    query_tag = {
        "category": category,
        "subcategory": subcategory,
        "intent": intent,
        "complexity": complexity,
        "response_type": response_type,
        "suggested_chart": suggested_chart,
    }

    logger.info("Response tagged", metadata=query_tag)

    return {"query_tag": query_tag}


def _determine_complexity(state: AgentState) -> str:
    """Determine query complexity based on category and characteristics."""
    category = state.get("category", "")
    subcategory = state.get("subcategory", "")

    if category in [
        "Management & Reporting",
        "COPOMIS & Data Quality",
        "Requires Additional CBS Data",
    ]:
        return "Advanced"

    if subcategory in [
        "CAGR",
        "Seasonality",
        "Volatility",
        "Statistical Outlier",
        "Executive Summary",
        "CEO Briefing",
        "Board Summary",
    ]:
        return "Advanced"

    if category in ["Balance & Position"] and subcategory == "Current Balance":
        return "Basic"

    return "Intermediate"


def _determine_response_type(intent: str, subcategory: str) -> str:
    """Determine the response format type based on intent."""
    mapping = {
        "Balance": "KPI",
        "Average": "KPI + trend",
        "Comparison": "KPI + variance",
        "Growth": "KPI + narrative",
        "Composition": "Table + pie chart",
        "Ratio": "KPI + trend",
        "Trend": "Time series + narrative",
        "Anomaly": "Exception table + narrative",
        "Report": "Narrative + KPI table",
        "Validation": "Exception table + narrative",
        "Date/Period": "Table + narrative",
        "Unsupported": "Explanation",
    }
    return mapping.get(intent, "Narrative")


def _determine_chart_type(intent: str, subcategory: str, category: str) -> str:
    """Suggest an appropriate chart type for the response."""
    if "Composition" in subcategory or "Mix" in subcategory:
        return "Pie"

    if intent == "Trend" or "Trend" in subcategory or "Historical" in category or "Seasonality" in subcategory:
        return "Line"

    if "Day-on-Day" in subcategory or "Month-on-Month" in subcategory:
        return "Column"

    if "Ranking" in subcategory or "Top" in subcategory or "Largest" in subcategory:
        return "Bar"

    if intent == "Report":
        return "Mixed"

    return "None"
