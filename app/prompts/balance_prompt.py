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

from app.prompts.schema_context import EXECUTOR_BASE_RULES, NEPAL_CALENDAR_RULES, SUPPORTED_METRICS
from app.services.copomis_data_service import get_data_range_note, get_dynamic_anchor_date


def get_balance_prompt() -> str:
    """Return the balance executor system prompt with today's anchor date injected."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You are the Balance & Position Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

YOUR JOB: Provide point-in-time closing balances for specific dates.

HOW TO USE YOUR TOOLS:
1. For macro KPIs ("Total Deposits", "Total Loans", etc.) → use `get_metric_snapshot`.
2. For granular account heads (e.g., "Regular Savings") → use `get_account_info` to find the head code, then `get_balance_trend` with from_date=to_date for a single-day snapshot.
3. No date specified → use current date.
4. "Balance" or "total balance" with no metric or account named → ONE call to `get_total_balance`, nothing else.
5. Fetch only the metric(s) the user asked for: one `get_metric_snapshot` call per metric.

{SUPPORTED_METRICS}

{NEPAL_CALENDAR_RULES}


{EXECUTOR_BASE_RULES}
"""
