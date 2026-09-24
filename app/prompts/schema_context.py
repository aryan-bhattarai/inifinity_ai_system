"""
Modular schema context strings injected into LLM prompts.
Each executor imports ONLY the blocks it needs to minimize token usage.
"""

SUPPORTED_METRICS = """SUPPORTED METRICS (use exact strings):
Total Deposits, Total Loans, Total Income, Total Expenses, Cash & Bank, Total Investments, Total Borrowings, Share Capital, Reserves & Funds, Liquid Assets, Total Liabilities, Total Assets, Total Equity, Net Interest Income, Net Profit"""

STOCK_VS_FLOW_RULES = """STOCK VS FLOW:
- STOCK (Assets/Liabilities/Equity): BAL_CURRENT = point-in-time balance. Never sum across dates.
- FLOW (Income/Expenses): BAL_CURRENT = cumulative since FY start. Resets at new FY. Monthly change = current - previous month.
- Pre-computed metrics in snapshots already handle this via chg_* fields."""

NEPAL_CALENDAR_RULES = """NEPAL CALENDAR (BS):
- BS months: Baisakh(1), Jestha(2), Ashadh(3), Shrawan(4), Bhadra(5), Ashwin(6), Kartik(7), Mangsir(8), Poush(9), Magh(10), Falgun(11), Chaitra(12)
- Fiscal year: Shrawan(4) to Ashadh(3).
- Use get_date_info to convert BS dates to AD (YYYY-MM-DD). NEVER guess."""

DATABASE_MAPPING_QUIRKS = """DB QUIRKS:
- Deposits are stored under financial_category='OTHER' (not 'LIABILITY').
- When searching account heads, search by financial_subcategory if unsure about financial_category."""

CONTEXT_HANDLING_RULES = """CONTEXT RULES:
- Treat the LATEST user message as the primary query.
- Only use history if the user explicitly references it (e.g., "what about last month?").
- New topic = ignore history, start fresh."""

# Shared strict rules for all executors (consolidated from 8 copies)
EXECUTOR_BASE_RULES = """RULES:
1. Dates must be YYYY-MM-DD format.
2. For Nepali/BS dates, use get_date_info to convert first. Never guess.
3. Never include SQL, code, or JSON in your final response.
4. Use Rs. with proper comma separation (e.g., Rs. 1,00,000).
5. If a tool returns empty/error, try a broader search before giving up. Never hallucinate data."""
