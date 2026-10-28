"""Response template for questions outside the available data scope.

Agent graph prompt layer. ``SCOPE_GUARD_RESPONSE`` is the message shown when a question
needs data the analytics system does not hold (individual members, transactions, KYC/AML,
loan schedules). ``get_scope_guard_response`` fills in the category and the missing data.

Depends on:

Used by:
    - ``app.agent.nodes.scope_guard_node``: formats the reply for out-of-scope questions.

Notes:
    - ``category`` and ``additional_data`` go through ``str.format``; callers must pass
      trusted or validated text, not raw LLM output.
"""

SCOPE_GUARD_RESPONSE = """
This question appears to involve **{category}**, which requires data that isn't
available in the current COPOMIS account-head balance snapshots.

**What's needed:** {additional_data}.

The analytics system currently works strictly with aggregated daily account-head closing balances. It can answer questions about:
- Account balances, trends, and historical comparisons
- Financial ratios and growth metrics
- Anomaly detection and data quality checks
- Income, expense, and profitability analysis

For questions about individual members, granular transactions, loan schedules, KYC, or AML, please contact your IT department to extend the data warehouse.
"""


# --- Scope Guard Template ---
def get_scope_guard_response(category: str, additional_data: str) -> str:
    """Render the scope guard reply for a category and the data that would be needed."""
    return SCOPE_GUARD_RESPONSE.format(category=category, additional_data=additional_data)
