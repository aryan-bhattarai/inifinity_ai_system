from app.tools.analytics_tools import analytics_tools, generate_analytics_chart
from app.tools.dashboard_tools import (
    dashboard_tools,
    get_current_snapshot,
    get_daily_snapshot,
    get_data_coverage,
    get_monthly_flow_data,
    get_monthly_stock_changes,
    get_monthly_stock_data,
    get_ytd_flow_data,
)
from app.tools.sql_tools import (
    execute_read_only_sql,
    get_database_schema,
    sql_tools,
)

# Combined tool list: dashboard tools first (preferred), then analytics, then SQL fallback
all_tools = dashboard_tools + analytics_tools + sql_tools

__all__ = [
    # Dashboard analytics tools (structured, preferred by LLM)
    "get_data_coverage",
    "get_monthly_flow_data",
    "get_monthly_stock_data",
    "get_monthly_stock_changes",
    "get_ytd_flow_data",
    "get_daily_snapshot",
    "get_current_snapshot",
    "dashboard_tools",
    # Analytics tools
    "generate_analytics_chart",
    "analytics_tools",
    # Raw SQL tools (fallback for edge-case queries)
    "get_database_schema",
    "execute_read_only_sql",
    "sql_tools",
    # Combined list
    "all_tools",
]
