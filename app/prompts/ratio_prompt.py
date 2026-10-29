"""System prompt for the Financial Ratio and Health executor.

Agent graph prompt layer. ``get_ratio_prompt`` returns the system prompt string
for the Financial Ratio and Health
executor: its job description, tool-usage strategy and the shared rule blocks.
It steers the model to ``get_ratio_snapshot``.
The anchor date is read at call time so the model always knows today's date. The text is
plain prompt content with no user data or secrets.

Depends on:
    - ``app.prompts.schema_context``: shared rule blocks appended to the prompt.
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.agent.nodes.ratio_executor_node``:
      calls ``get_ratio_prompt`` to build the executor system prompt.

Notes:
    - Prompt text is behaviour: edit it only deliberately, it changes model output.
"""

from app.prompts.schema_context import EXECUTOR_BASE_RULES, NEPAL_CALENDAR_RULES
from app.services.copomis_data_service import get_data_range_note, get_dynamic_anchor_date


def get_ratio_prompt() -> str:
    """Return the ratio executor system prompt with today's anchor date injected."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You are the Financial Ratio & Health Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

YOUR JOB: Analyze the pre-computed banking ratios.

AVAILABLE RATIOS: loan_to_deposit (this is the CD ratio: Total Loans / Total Deposits x 100), liquid_assets_to_deposit, borrowing_to_deposit, loan_to_assets, investment_to_assets, borrowing_to_assets, expense_to_income (Total Expenses / Total Income x 100), cash_to_deposit, staff_expense_ratio, interest_income_ratio, net_interest_income (an amount), and the 30-day changes loan_to_deposit_chg_30d and expense_to_income_chg_30d. A ratio is empty when its divisor is zero. There is NO NPL ratio: if asked for it, say it is not available.

HOW TO USE YOUR TOOLS:
1. `get_ratio_snapshot`   point-in-time ratio values (using `date`) OR how ratios evolved over time (compulsarily providing both `from_date` and `to_date`).
2. Always provide brief context on what the ratio implies for bank health (e.g., "High CD Ratio = aggressive lending, tighter liquidity").

{NEPAL_CALENDAR_RULES}

{EXECUTOR_BASE_RULES}
"""
