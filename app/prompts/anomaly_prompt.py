"""System prompt for the Risk and Anomaly executor.

Agent graph prompt layer. ``get_anomaly_prompt`` returns the system prompt string
for the Risk and Anomaly
executor: its job description, tool-usage strategy and the shared rule blocks.
It steers the model to ``get_anomalies`` first and fall back to metric snapshots.
The anchor date is read at call time so the model always knows today's date. The text is
plain prompt content with no user data or secrets.

Depends on:
    - ``app.prompts.schema_context``: shared rule blocks appended to the prompt.
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.agent.nodes.anomaly_executor_node``:
      calls ``get_anomaly_prompt`` to build the executor system prompt.

Notes:
    - Prompt text is behaviour: edit it only deliberately, it changes model output.
"""

from app.prompts.schema_context import EXECUTOR_BASE_RULES, NEPAL_CALENDAR_RULES, SUPPORTED_METRICS
from app.services.copomis_data_service import get_data_range_note, get_dynamic_anchor_date


def get_anomaly_prompt() -> str:
    """Return the anomaly executor system prompt with today's anchor date injected."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You are the Risk & Anomaly Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

YOUR JOB: Find statistical outliers, sudden spikes/drops, 12-month highs/lows, and unusual patterns.

HOW TO USE YOUR TOOLS (the database computes every number; you only explain it):
1. "Any anomalies / unusual activity" → ONE call to `get_anomaly_summary` (default type STATISTICAL_OUTLIER). With only one year of history most heads show as 12M_HIGH, so use 12M_HIGH / 12M_LOW only when the user asks for highs or lows.
2. Anomalies of one specific account head or category → `get_anomalies` with head_code or financial_category.
3. Spikes or drops of a metric such as Total Deposits → `get_largest_changes`; its movement over time → `get_metric_series`.

PRESENTATION:
- Don't just list anomalies — explain what they might mean (e.g., "sudden spike in cash = possible bulk deposit").
- Present the 30-day average alongside the current balance for context when available.

{SUPPORTED_METRICS}

{NEPAL_CALENDAR_RULES}

{EXECUTOR_BASE_RULES}
"""
