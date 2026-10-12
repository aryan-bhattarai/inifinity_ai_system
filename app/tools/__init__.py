from app.tools.copomis_tools import (
    copomis_tools,
    get_account_info,
    get_anomalies,
    get_balance_trend,
    get_cagr,
    get_date_info,
    get_metric_snapshot,
    get_ratio_snapshot,
)
from app.tools.analytics_tools import analytics_tools, generate_analytical_chart

# Combined tool list: COPOMIS tools first (preferred), then analytics
all_tools = copomis_tools + analytics_tools

__all__ = [
    # COPOMIS structured tools (preferred by LLM)
    "get_metric_snapshot",
    "get_balance_trend",
    "get_ratio_snapshot",
    "get_anomalies",
    "get_cagr",
    "get_account_info",
    "get_date_info",
    "copomis_tools",
    # Analytics tools
    "generate_analytical_chart",
    "analytics_tools",
    # Combined list
    "all_tools",
]
