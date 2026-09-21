"""
Static schema context strings injected into LLM prompts.
Eliminates the need for the LLM to call get_database_schema.
"""

VIEW_SCHEMAS = """AVAILABLE DATABASE VIEWS:

1. vw_MetricSnapshot — Pre-computed composite metrics with changes
   Columns: date_ad (date), date_bs (varchar), fiscal_year_bs, month_name_bs, metric_name, branch_name, metric_value (decimal), chg_day_abs, chg_day_pct, chg_month_abs, chg_month_pct, chg_yoy_abs, chg_yoy_pct, chg_fytd_abs, chg_fytd_pct
   Available metrics: Total Deposits, Total Loans, Total Income, Total Expenses, Cash & Bank, Total Investments, Total Borrowings, Share Capital, Reserves & Funds, Liquid Assets, Total Liabilities, Total Assets, Total Equity, Net Interest Income, Net Profit

2. vw_BalanceTrend — Individual account head balances with rolling statistics
   Columns: date_ad, date_bs, fiscal_year_bs, head_code, head_name_clean, financial_category (ASSET/LIABILITY/EQUITY/INCOME/EXPENSE/OTHER), branch_name, branch_code, bal_current (decimal), avg_30d, avg_90d, zscore_30d, trend_direction_30d (UP/DOWN/FLAT), trend_slope_30d, is_12m_high (bit), is_12m_low (bit)

3. vw_RatioSnapshot — Pre-computed financial ratios
   Columns: date_ad, date_bs, fiscal_year_bs, branch_name, loan_to_deposit, liquid_assets_to_deposit, borrowing_to_deposit, loan_to_assets, investment_to_assets, borrowing_to_assets, expense_to_income, staff_expense_ratio, interest_income_ratio, cash_to_deposit, net_interest_income

4. vw_Anomalies — Pre-filtered anomalous account heads
   Columns: date_ad, head_code, head_name_clean, financial_category, branch_name, branch_code, bal_current, avg_30d, zscore_30d, is_12m_high, is_12m_low, coeff_of_variation_30d, anomaly_type (STATISTICAL_OUTLIER/12M_HIGH/12M_LOW)

5. vw_CAGR — Multi-year compound annual growth rates
   Columns: date_ad, metric_name, branch_name, period_years (1/3/5/10), beginning_value, ending_value, cagr_pct"""

METRIC_DEFINITIONS = """METRIC DEFINITIONS:
- Total Deposits = Sum of Regular Saving, Optional Saving, Fixed/Recurring Saving, Child Saving (liability accounts under head 30.x)
- Total Loans = Sum of Business Loan, Microfinance Loan, Agriculture Loan, Land & Building Loan, Education Loan, Hire Purchase Loan, Others Loan (asset accounts under head 110.x)
- Cash & Bank = Cash in Hand + Cash in Vault + all bank balances (asset accounts under heads 80.x + 90.x)
- Total Income = All income heads (160.x) — CUMULATIVE within fiscal year, resets at FY start
- Total Expenses = All expense heads (150.x) — CUMULATIVE within fiscal year, resets at FY start
- Net Interest Income = Interest Income (160.4 + 160.5 + 160.13) minus Interest Expense (150.9.x)
- Net Profit = Total Income minus Total Expenses
- Total Assets = Cash & Bank + Investments + Loans + Other Assets
- Total Liabilities = Deposits + Borrowings + Security Deposits + Payables + Other Liabilities
- Total Equity = Share Capital + Reserves & Funds
- Liquid Assets = Cash + Bank + eligible liquid investments (80.x + 90.x + 100.x)
- Total Investments = All investment heads (100.x)
- Total Borrowings = All borrowing heads (40.x)
- Share Capital = Paid-up share capital (10.x)
- Reserves & Funds = All reserve and fund heads (20.x)"""

STOCK_VS_FLOW_RULES = """CRITICAL — STOCK VS FLOW RULES:
- STOCK accounts (Assets, Liabilities, Equity — financial_category in ASSET/LIABILITY/EQUITY):
  BAL_CURRENT is the actual outstanding balance at a point in time.
  NEVER sum stock values across dates. Monthly change = BAL_CURRENT - BAL_PREV_MONTH.
  For "current" questions, use the latest date's BAL_CURRENT.

- FLOW accounts (Income, Expenses — financial_category in INCOME/EXPENSE):
  BAL_CURRENT is CUMULATIVE since fiscal year start. It resets to 0 at new FY.
  Monthly earning/spending = BAL_CURRENT - BAL_PREV_MONTH.
  FY total = just BAL_CURRENT (it's already the cumulative sum).
  NEVER average cumulative flow values — it's meaningless.

- The is_cumulative_fy flag in DIM_ACCOUNT_HEAD tells you which type each account is.
- All pre-computed metrics in vw_MetricSnapshot already handle this correctly — the chg_* columns give you the right changes."""

NEPAL_CALENDAR_RULES = """NEPAL CALENDAR (BIKRAM SAMBAT) RULES:
- Nepal uses the Bikram Sambat (BS) calendar alongside the Gregorian (AD) calendar.
- BS months: Baisakh(1), Jestha(2), Ashadh(3), Shrawan(4), Bhadra(5), Ashwin(6), Kartik(7), Mangsir(8), Poush(9), Magh(10), Falgun(11), Chaitra(12)
- Nepal fiscal year runs from Shrawan (month 4) to Ashadh (month 3).
- Q1 = Shrawan, Bhadra, Ashwin (months 4-6)
- Q2 = Kartik, Mangsir, Poush (months 7-9)
- Q3 = Magh, Falgun, Chaitra (months 10-12)
- Q4 = Baisakh, Jestha, Ashadh (months 1-3)
- Use the get_date_info tool to convert between BS and AD dates.
- DIM_DATE contains the governed BS↔AD calendar mapping.
- Always clarify to the user whether dates are BS or AD."""

DATABASE_MAPPING_QUIRKS = """DATABASE MAPPING QUIRKS:
- Deposits (Savings, Fixed, Recurring, etc.) are stored under financial_category='OTHER' (NOT 'LIABILITY').
- Security Deposits, Payables, and Other Liabilities are also stored under financial_category='OTHER'.
- When searching account heads, do NOT assume standard accounting categories. If unsure, search by financial_subcategory alone."""

FULL_SCHEMA_CONTEXT = f"""{VIEW_SCHEMAS}

{METRIC_DEFINITIONS}

{STOCK_VS_FLOW_RULES}

{NEPAL_CALENDAR_RULES}

{DATABASE_MAPPING_QUIRKS}"""
