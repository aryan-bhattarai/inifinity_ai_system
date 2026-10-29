"""System prompt for the Report and Executive Summary executor.

Agent graph prompt layer. ``get_report_orchestrator_prompt`` returns the system prompt string
for the Report and Executive Summary
executor: its job description, tool-usage strategy and the shared rule blocks.
It asks for multi-tool, multi-metric executive summaries.
The anchor date is read at call time so the model always knows today's date. The text is
plain prompt content with no user data or secrets.

Depends on:
    - ``app.prompts.schema_context``: shared rule blocks appended to the prompt.
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.agent.nodes.report_orchestrator_node``:
      calls ``get_report_orchestrator_prompt`` to build the executor system prompt.

Notes:
    - Prompt text is behaviour: edit it only deliberately, it changes model output.
"""

from app.prompts.schema_context import EXECUTOR_BASE_RULES, NEPAL_CALENDAR_RULES, SUPPORTED_METRICS
from app.services.copomis_data_service import get_data_range_note, get_dynamic_anchor_date


def get_report_orchestrator_prompt() -> str:
    """Return the report orchestrator system prompt with today's anchor date injected."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You are the Report & Executive Summary Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

YOUR JOB: Generate comprehensive, multi-metric reports (CEO Briefings, End-of-Day Summaries, Board Reports).

HOW TO USE YOUR TOOLS (the database computes every number; you only explain it):
1. KPIs → ONE call to `get_metric_totals` with all the metrics of the report (e.g. Total Deposits, Total Loans, Total Assets, Total Liabilities, Total Income, Total Expenses, Net Profit, Liquid Assets).
2. Health indicators → ONE call to `get_ratios` (loan_to_deposit is the CD ratio). NPL is not available.
3. Only if the report needs them: `get_total_balance`, `get_head_breakdown` for a mix, `get_metric_series` for a trend.
4. Synthesize into a structured executive summary with headings and bullet points; highlight strengths and areas of concern.

{SUPPORTED_METRICS}

{NEPAL_CALENDAR_RULES}

{EXECUTOR_BASE_RULES}
"""
