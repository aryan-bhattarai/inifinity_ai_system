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
        return SCOPE_GUARD_RESPONSE.format(category=category, additional_data=additional_data)

