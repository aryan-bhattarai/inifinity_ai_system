"""Tool registry for the agent graph.

Tool layer. Re-exports the COPOMIS data tools from ``copomis_tools`` (metric snapshot,
balance trend, ratio snapshot, anomalies, CAGR, account info, date info) and the chart
tool from ``analytics_tools``. ``all_tools`` lists the COPOMIS tools first, then the
chart tool.

Depends on:
    - ``app.tools.analytics_tools``: chart tool.
    - ``app.tools.copomis_tools``: scoped data tools.

Used by:
    - ``app.agent.nodes.tool_execution_node``: resolves tool calls from ``all_tools``.
    - ``tests.test_tenancy``: loads ``app.tools.copomis_tools`` through this package.
"""

from app.tools.analytics_tools import analytics_tools, generate_analytical_chart
from app.tools.copomis_tools import (
    copomis_tools,
    get_account_info,
    get_anomalies,
    get_balance_trend,
    get_cagr,
    get_date_info,
    get_metric_snapshot,
    get_ratio_snapshot,
    get_total_balance,
)
from app.tools.summary_tools import summary_tools

# Combined tool list: database summaries first (preferred), then COPOMIS rows, then analytics
all_tools = summary_tools + copomis_tools + analytics_tools

__all__ = [
    # COPOMIS structured tools (preferred by LLM)
    "get_metric_snapshot",
    "get_balance_trend",
    "get_total_balance",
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
    "summary_tools",
    "all_tools",
]
