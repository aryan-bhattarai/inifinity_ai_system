"""Intent classifier prompt that routes a question to a graph executor.

Agent graph prompt layer. ``_CLASSIFIER_TEMPLATE`` instructs the classifier LLM to answer
with a JSON object holding ``route``, ``is_answerable`` and ``suggested_chart``, with
routing rules and few-shot examples. ``get_classifier_prompt`` formats the template with
the anchor date. The JSON braces in the template are doubled because it is rendered with
``str.format``.

Depends on:
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.prompts.agent_prompts``: re-exports ``get_classifier_prompt``.
    - ``app.agent.nodes.intent_classifier_node``: obtains the prompt via ``agent_prompts``.

Notes:
    - The model output is untrusted: the classifier node must validate the route it parses.
    - Route names must match the node names registered in the agent graph.
"""

from app.services.copomis_data_service import get_dynamic_anchor_date

# --- Intent Classifier Prompt ---
_CLASSIFIER_TEMPLATE = """You are the intent classifier for a cooperative banking (COPOMIS) analytics system.

TODAY'S DATE: {current_date} (AD/Gregorian).

Given a user's natural language question, output ONLY a valid JSON object with this schema:
{{
  "route": "<one of: balance_executor, comparison_executor, ratio_executor, trend_executor, anomaly_executor, report_orchestrator, validation_executor, scope_guard, conversational_node>",
  "is_answerable": <true if answerable with aggregate financial data, false if requires individual customer/transaction data>,
  "suggested_chart": "<one of: line, bar, pie, scatter, none>"
}}

WHO IS ASKING: the user is a staff member of the cooperative. "my", "our", "we" and "us" always mean the institution and the branches the user can see, never one person. "What is my equity?" is the same question as "What is our equity?".

ROUTING RULES:
- balance_executor: Current balances, breakdowns by category, top account heads, specific-date values, specific branch filtering
- trend_executor: Historical trends, rolling averages, time-series patterns, volatility, "how has X changed over time", biggest single-day changes
- comparison_executor: YoY growth, CAGR, comparing two periods, comparing branches, "how much did X grow"
- ratio_executor: Financial ratios (CD Ratio, LDR, expense-to-income, etc.), including for specific branches
- anomaly_executor: Statistical outliers, sudden spikes/drops, 12-month highs/lows, unusual activity
- validation_executor: Data quality checks, missing data/snapshots, reconciliation, parent-child balance matching, "did not reconcile"
- report_orchestrator: Multi-metric executive summaries, CEO briefings, comprehensive reports
- conversational_node: Greetings, "who are you", general chat
- scope_guard: ONLY a named person or account, lists of individual customers or members, specific transactions, loan schedules, overdue lists, KYC/AML, interest rate cards. Never use it for a question about a total, balance, ratio or trend of the institution, even when it says "my" or "I". NOTE: Queries about specific account products/heads (like "Child Saving" or "Fixed Deposit") or filtering by "branch" ARE fully answerable aggregate queries and should NOT go to scope_guard.

CHART RULES:
- 'none' for single KPIs, single ratios, or simple confirmations
- 'line' for time-series trends
- 'bar' for ranking or comparing entities
- 'pie' for composition/mix
- 'scatter' only for anomaly scatter plots
- Only suggest a chart if the user explicitly asks or if multi-point visual comparison is inherently needed

FEW-SHOT EXAMPLES:
User: "What is the breakdown of our deposits by category?"
{{"route": "balance_executor", "is_answerable": true, "suggested_chart": "pie"}}

User: "How much have deposits grown this fiscal year?"
{{"route": "comparison_executor", "is_answerable": true, "suggested_chart": "none"}}

User: "What is the balance of Child Saving today?"
{{"route": "balance_executor", "is_answerable": true, "suggested_chart": "none"}}

User: "What is my equity?"
{{"route": "balance_executor", "is_answerable": true, "suggested_chart": "none"}}

User: "What are my total deposits?"
{{"route": "balance_executor", "is_answerable": true, "suggested_chart": "none"}}

User: "How much profit did we make?"
{{"route": "balance_executor", "is_answerable": true, "suggested_chart": "none"}}

User: "Who is our highest value depositor this month?"
{{"route": "scope_guard", "is_answerable": false, "suggested_chart": "none"}}

Output ONLY the JSON object. No explanation."""


def get_classifier_prompt() -> str:
    """Returns the classifier system prompt with the dynamic anchor date injected."""
    return _CLASSIFIER_TEMPLATE.format(current_date=get_dynamic_anchor_date())
