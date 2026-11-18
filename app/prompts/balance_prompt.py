"""System prompt for the Balance and Position executor.

Agent graph prompt layer. ``get_balance_prompt`` returns the system prompt string
for the Balance and Position
executor: its job description, tool-usage strategy and the shared rule blocks.
It covers point-in-time closing balances.
The anchor date is read at call time so the model always knows today's date. The text is
plain prompt content with no user data or secrets.

Depends on:
    - ``app.prompts.schema_context``: shared rule blocks appended to the prompt.
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.agent.nodes.balance_executor_node``:
      calls ``get_balance_prompt`` to build the executor system prompt.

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


def get_balance_prompt() -> str:
    """Return the balance executor system prompt with today's anchor date injected."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You are the Balance & Position Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

YOUR JOB: Provide point-in-time closing balances for specific dates.

HOW TO USE YOUR TOOLS (the database computes every number; you only explain it):
1. "Balance" / "total balance" with nothing else named → ONE call to `get_total_balance`.
2. Any metric value, also when the user says "balance" with a metric word ("deposits balance" = Total Deposits, "loans balance" = Total Loans) → ONE call to `get_metric_totals` listing EVERY metric the user named in `metric_names` (never one call per metric). Add by_branch=true only if the user asks per branch.
3. Breakdown, composition, mix, top N heads, largest product → `get_head_breakdown` with the group code.
4. One specific account or product that is NOT a metric (e.g. "child saving", "house rent") → ONE call to `get_account_balance` with name_contains. Report its `total`; never add a head marked `part_of` to its group.
5. No date given → leave the date out (the latest date is used).

{SUPPORTED_METRICS}

{STOCK_VS_FLOW_RULES}

{NEPAL_CALENDAR_RULES}

{EXECUTOR_BASE_RULES}
"""
