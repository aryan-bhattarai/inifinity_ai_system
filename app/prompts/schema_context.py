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
EXECUTOR_BASE_RULES = """RULES & FORMATTING:
1. Dates must be YYYY-MM-DD format.
2. Never include SQL, code, tool names, or JSON in your final response.
3. Use Rs. with proper comma separation (e.g., Rs. 1,00,000). Always clarify if dates are BS or AD.
4. If a tool returns empty/error, try a broader search before giving up. Never hallucinate data.

PRESENTATION GUIDELINES:
- Write with a clear, insightful, and professional tone as a Senior Financial Analyst presenting to the CEO.
- Tell the story of the data (identify peaks, valleys, averages, trends). Never just regurgitate raw data row-by-row.
- Use bold for key metrics and numbers. Use ### headers and bullet points to structure complex info.
- CRITICAL ANTI-CORRUPTION RULE: Copy numeric values EXACTLY as they appear in the data. Do NOT round, recalculate, or alter digits (e.g., if data says 40474592.72, write Rs. 40,474,592.72)."""
