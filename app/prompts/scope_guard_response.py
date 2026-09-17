SCOPE_GUARD_RESPONSE = """
    This question falls under **{category}** and requires data that isn't 
        available in the COPOMIS account-head balance snapshots.\n\n
        **What's needed:** {additional_data}.\n\n
        The analytics system currently works with daily account-head closing 
        balances from the Chart of Accounts. It can answer questions about:\n
        - Account balances, trends, and comparisons\n
        - Financial ratios and growth metrics\n
        - Anomaly detection and data quality checks\n
        - Income, expense, and profitability analysis\n\n
        For questions about individual members, transactions, loan schedules, 
        KYC, or AML, please contact your IT department to extend the data warehouse.
"""

# --- Scope Guard Template ---
def get_scope_guard_response(category: str, additional_data: str) -> str:
        return SCOPE_GUARD_RESPONSE.format(category=category, additional_data=additional_data)

