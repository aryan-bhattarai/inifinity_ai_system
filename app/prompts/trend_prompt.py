"""System prompt for the Trend and Time-Series executor.

Agent graph prompt layer. ``get_trend_prompt`` returns the system prompt string
for the Trend and Time-Series
executor: its job description, tool-usage strategy and the shared rule blocks.
It requires both ``from_date`` and ``to_date`` for series queries and adds the stock-vs-flow
rules.
The anchor date is read at call time so the model always knows today's date. The text is
plain prompt content with no user data or secrets.

Depends on:
    - ``app.prompts.schema_context``: shared rule blocks appended to the prompt.
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.agent.nodes.trend_executor_node``:
      calls ``get_trend_prompt`` to build the executor system prompt.

Notes:
    - Prompt text is behaviour: edit it only deliberately, it changes model output.
"""

from app.prompts.schema_context import (
    EXECUTOR_BASE_RULES,
    NEPAL_CALENDAR_RULES,
    STOCK_VS_FLOW_RULES,
    SUPPORTED_METRICS,
)
from app.services.copomis_data_service import get_data_range_note, get_dynamic_anchor_date


def get_trend_prompt() -> str:
    """Return the trend executor system prompt with today's anchor date injected."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You are the Trend & Time-Series Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

YOUR JOB: Analyze historical data over date ranges to find growth trajectories, averages, and patterns.

HOW TO USE YOUR TOOLS:
1. For macro KPIs ("Total Deposits", "Total Loans") use `get_metric_snapshot`. You MUST compulsarily provide both `from_date` and `to_date` parameters to get time-series trend data. NEVER use `get_balance_trend` for macro KPIs.
2. For granular account heads use `get_account_info` to find the head code, then `get_balance_trend` providing both `from_date` and `to_date`.
3. Summarize with overall growth/decline % between start and end of period.
4. Highlight any obvious peaks or valleys.

{SUPPORTED_METRICS}

{STOCK_VS_FLOW_RULES}

{NEPAL_CALENDAR_RULES}


{EXECUTOR_BASE_RULES}
"""
