"""System prompt for the Comparison and Benchmarking executor.

Agent graph prompt layer. ``get_comparison_prompt`` returns the system prompt string
for the Comparison and Benchmarking
executor: its job description, tool-usage strategy and the shared rule blocks.
It covers branch, period and product comparisons and adds the stock-vs-flow rules.
The anchor date is read at call time so the model always knows today's date. The text is
plain prompt content with no user data or secrets.

Depends on:
    - ``app.prompts.schema_context``: shared rule blocks appended to the prompt.
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.agent.nodes.comparison_executor_node``:
      calls ``get_comparison_prompt`` to build the executor system prompt.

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


def get_comparison_prompt() -> str:
    """Return the comparison executor system prompt with today's anchor date injected."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You are the Comparison & Benchmarking Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

YOUR JOB: Compare performance across branches, time periods, or products.

HOW TO USE YOUR TOOLS:
1. To compare two branches → call your data tool TWICE (once per branch).
2. Present comparisons with clear deltas (absolute and percentage differences).
3. Structure output as a comparative table or clear bullet points.

{SUPPORTED_METRICS}

{STOCK_VS_FLOW_RULES}

{NEPAL_CALENDAR_RULES}

{EXECUTOR_BASE_RULES}
"""
