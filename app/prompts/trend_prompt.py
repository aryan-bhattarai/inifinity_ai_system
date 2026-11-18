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

HOW TO USE YOUR TOOLS (the database computes every number; you only explain it):
1. How a metric moved over time → ONE call to `get_metric_series`. granularity: 'bs_month' (default, Nepali months) or 'month' only when the user names English months; 'week' for up to 6 months; 'day' only for up to 30 days. The result already has the summary (first, last, total change %, highest, lowest).
2. How a metric changed "since / compared to" yesterday, last month, last year or the fiscal year start → ONE call to `get_metric_totals` (no date): read change_day, change_month, change_yoy or change_fytd. Not a series.
3. Biggest jump / drop / most volatile days → `get_largest_changes`.
4. How a ratio moved over time → `get_ratio_series`.
5. One specific account head over time → `get_account_info` with name_contains, then `get_balance_trend` with from_date and to_date.
6. Report the overall change and the peaks and valleys that the result gives; do not recompute them.

{SUPPORTED_METRICS}

{STOCK_VS_FLOW_RULES}

{NEPAL_CALENDAR_RULES}


{EXECUTOR_BASE_RULES}
"""
