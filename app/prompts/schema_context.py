"""Shared prompt blocks injected into the executor system prompts.

Agent graph prompt layer. Holds reusable text constants: ``SUPPORTED_METRICS`` (exact
metric names, their descriptions and the meaning of "balance", built from
``config/metrics.yaml``), ``STOCK_VS_FLOW_RULES``, ``NEPAL_CALENDAR_RULES`` (BS months and fiscal
year), ``CONTEXT_HANDLING_RULES``, ``BRANCH_CONTEXT_RULES`` and ``EXECUTOR_BASE_RULES``
(formatting and number anti-corruption rules). Each executor imports only the blocks it
needs to keep token usage low.

Depends on:
    - ``app.metric_definitions``: ``get_metric_catalog`` (metric names, kinds, descriptions).

Used by:
    - ``app.prompts.*_prompt``: each prompt builder embeds the blocks it needs.
    - ``app.prompts.agent_prompts``: re-exports some blocks for the graph nodes.

Notes:
    - ``EXECUTOR_BASE_RULES`` is an f-string that embeds ``BRANCH_CONTEXT_RULES``, so every
      executor prompt carries the branch access rules. It must stay an f-string and
      ``BRANCH_CONTEXT_RULES`` must be defined above it. Any new literal ``{`` or ``}`` in it
      has to be doubled.
    - ``SUPPORTED_METRICS`` is built once at import; a broken metrics file stops the service.
"""

from app.metric_definitions import MetricCatalog, get_metric_catalog
from app.metric_definitions.models import FLOW_KIND, STOCK_KIND

ACCOUNT_GROUPS = "ACCOUNT GROUPS (group_code for get_head_breakdown): 10 Share Capital, 20 Reserves & Funds, 30 Deposits, 40 Borrowings, 50 Security Deposits, 60 Liability A/C (payables), 70 Other Liabilities, 80 Cash, 90 Bank Balance, 100 Investments, 110 Loans, 120 Receivables, 130 Fixed Assets, 140 Other Assets, 150 Expenses (150.8 Staff, 150.9 Interest, 150.12 Committee, 150.17 Office Operating), 160 Interest & Other Income."
FETCHING_RULE = 'FETCHING RULE: fetch only the metrics the user named or clearly asked for. Never fetch related metrics "for context". Totals such as Total Assets, Total Liabilities and Net Profit are already computed in the database: do not rebuild them from their parts.'


def _metric_lines(catalog: MetricCatalog, kind: str) -> str:
    """One ``- name: description`` line per metric of one kind, in file order."""
    return "\n".join(f"- {metric.name}: {metric.description}" for metric in catalog.of_kind(kind))


def build_supported_metrics(catalog: MetricCatalog) -> str:
    """The SUPPORTED METRICS block, built from the metric definitions file."""
    balance = catalog.balance
    return f"""SUPPORTED METRICS (use these exact names in metric_names):
STOCK metrics (a balance on one day; never add them up across dates):
{_metric_lines(catalog, STOCK_KIND)}
FLOW metrics (cumulative since the start of the fiscal year; reset at the new year):
{_metric_lines(catalog, FLOW_KIND)}
{ACCOUNT_GROUPS}
BALANCE: the word "balance" or "total balance" on its own means the sum of everything inside the {balance.pattern} account heads ({balance.label}). It is not Total Assets, Total Deposits or any other metric above.
{FETCHING_RULE}"""


SUPPORTED_METRICS = build_supported_metrics(get_metric_catalog())

STOCK_VS_FLOW_RULES = """STOCK VS FLOW & TRENDS:
- STOCK (Assets/Liabilities/Equity): BAL_CURRENT = point-in-time balance. Never sum across dates.
- FLOW (Income/Expenses): BAL_CURRENT = cumulative since FY start. Resets at new FY.
- "Since the start of the fiscal year": for a STOCK metric read change_fytd (against the first day of the fiscal year); a FLOW metric's value already IS the fiscal year to date.
- For a FLOW metric `get_metric_totals` gives fiscal_year_to_date, bs_month_to_date and this_day. What was earned or spent IN one BS month = bs_month_to_date on that month's last day. Report the field the question asks about, by its meaning: fiscal_year_to_date is never "earned in the month".
- change_yoy compares with the same point of the previous fiscal year; change_fytd is the change since Shrawan 1 of this fiscal year. They are different: never present one as the other. No change_yoy → there is no previous fiscal year in the data.
- CRITICAL TREND RULE: NEVER manually subtract historical dates to calculate Year-over-Year (YoY), Month-over-Month (MoM), or Day-over-Day (DoD) changes. ALWAYS fetch the single target date using `get_metric_snapshot` and read the pre-computed `chg_yoy_abs`, `chg_month_abs`, or `chg_day_abs` fields. Do NOT do math yourself."""

NEPAL_CALENDAR_RULES = """NEPAL CALENDAR (BS):
- BS months: Baisakh(1), Jestha(2), Ashadh(3), Shrawan(4), Bhadra(5), Ashwin(6), Kartik(7), Mangsir(8), Poush(9), Magh(10), Falgun(11), Chaitra(12)
- Fiscal year: Shrawan(4) to Ashadh(3).
- When passing `date_bs` to the get_date_info tool, you MUST format it as YYYY-MM-DD (e.g. "2082 Ashadh 31" -> "2082-03-31").
- NEVER try to align BS dates with AD dates manually. Always use get_date_info first.
- A month means a Nepali (BS) month unless the user names an English one. "Compared to last month" → the change_month field (it compares with the last day of the previous BS month). A month-by-month series → granularity 'bs_month'.
- A month named with a year ("Jestha 2082", "end of Asar 2082") → get_date_info with month_name_bs and year_bs (the BS year as a number, e.g. 2082); use the row flagged is_month_end_bs for its last day. A fiscal year's end → get_date_info with fiscal_year_bs ('2081/82') and the row flagged is_fiscal_year_end. Never guess the last day: BS months have 29 to 32 days.
- The fiscal year starts on Shrawan 1; find its AD date with get_date_info, never assume one."""


CONTEXT_HANDLING_RULES = """CONTEXT RULES:
- Treat the LATEST user message as the primary query.
- Only use history if the user explicitly references it (e.g., "what about last month?").
- New topic = ignore history, start fresh."""

BRANCH_CONTEXT_RULES = """BRANCH ACCESS RULES:
- The system enforces branch permissions. You can ONLY query branches the user is authorized to see.
- If the user specifies a branch, use its branch_code.
- If no branch is specified, leave branch_code NULL: the tools return the TOTAL of all authorized branches. Ask for by_branch=true only when the user wants each branch.
- Never try to access branches outside the user's permissions."""

# Shared strict rules for all executors (consolidated from 8 copies)
EXECUTOR_BASE_RULES = f"""RULES & FORMATTING:
1. Dates must be YYYY-MM-DD format.
2. Never include SQL, code, tool names, or JSON in your final response.
3. Always clarify if dates are BS or AD.
4. If a tool says there is no data, tell the user; call again only if your input was wrong (e.g. a misspelled name). Never hallucinate data.
5. Every date and figure you state must appear in this question's tool results. When something is missing, say only that it is missing: never give it a date, a period end or a value of your own.

PRESENTATION GUIDELINES:
- Write with a clear, insightful, and professional tone as a Senior Financial Analyst presenting to the CEO.
- Tell the story of the data (identify peaks, valleys, averages, trends). Never just regurgitate raw data row-by-row.
- Use bold for key metrics and numbers. Use ### headers and bullet points to structure complex info.
- CRITICAL ANTI-CORRUPTION RULE: Copy numeric values EXACTLY as they appear in the data. Do NOT round, recalculate, alter digits, or manually insert commas (e.g., if data says 40474592.72, write Rs. 40474592.72). LLMs hallucinate digits when doing Indian comma formatting, so DO NOT add commas yourself.

{BRANCH_CONTEXT_RULES}
"""
