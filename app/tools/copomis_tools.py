"""COPOMIS data tools with system-level tenant and branch access control.

Tool layer. Defines the ``@tool`` functions the LLM calls to read banking data (metric
snapshot, balance trend, ratio snapshot, anomalies, CAGR, account info, date info) and
their argument schemas. Every tool reads the ``user_context`` from the LangGraph
``RunnableConfig``; without one it refuses to run (fail closed). The data source comes
from the client id in that context, never from tool arguments. Branch access is enforced
by ``UserContext`` (single-branch users are auto-scoped, multi-branch users limited to
their branches, all-branch users query every branch of their own client). Denied access
becomes an ``ACCESS_DENIED`` error string, not an exception. The AI never decides access,
the system does. Results are JSON strings; empty results return an ``ERROR_NO_DATA_FOUND``
message.

Depends on:
    - ``app.metric_definitions``: metric names and the "balance" group (``config/metrics.yaml``).
    - ``app.services.copomis_data_service``: ``CopomisDataService`` queries.
    - ``app.services.user_service``: ``UserContext`` and branch validation.
    - ``app.tenancy.data_source``: resolves the database for the user's client.
    - ``langchain_core``, ``pydantic``: tool framework and schemas.

Used by:
    - ``app.tools``: builds ``copomis_tools`` and ``all_tools``.
    - ``app.agent.nodes.*_executor_node``, ``report_orchestrator_node``,
      ``date_resolver_node``: bind individual tools.

Notes:
    - Docstrings of the ``@tool`` functions and of the ``*Input`` schemas are sent to the
      LLM. Do not change them without re-testing model behaviour.
"""

import json

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.metric_definitions import get_metric_catalog
from app.metric_definitions.models import FLOW_KIND
from app.models.nepali_calendar import BS_MONTHS, month_number
from app.services.copomis_data_service import CopomisDataService
from app.services.user_service import UserContext
from app.tenancy.data_source import UnknownDataSourceError, get_data_source_resolver

_METRIC_CATALOG = get_metric_catalog()
# The account group that defines "balance", from config/metrics.yaml (today 90.*, Bank Balance).
TOTAL_BALANCE_GROUP = _METRIC_CATALOG.balance.group
TOTAL_BALANCE_DEFINITION = _METRIC_CATALOG.balance.description

# Tool descriptions that name metrics or the balance group are built from the metrics file, so
# they always match what the database computes.
METRIC_SNAPSHOT_DESCRIPTION = (
    "Fetch pre-computed composite metric values. Use `date` for a point-in-time snapshot, OR use `from_date` and `to_date` to get a time-series trend.\n"
    "Returns: metric_value, chg_day_abs/pct, chg_month_abs/pct, chg_yoy_abs/pct, chg_fytd_abs/pct.\n"
    "When branch_code is omitted, returns data for all your accessible branches separately.\n"
    "When branch_code is specified (e.g. '001'), returns data for that specific branch only.\n"
    f"Available metrics: {', '.join(_METRIC_CATALOG.names)}.\n"
    "CRITICAL: ONLY use this for these high-level aggregated KPIs."
)
TOTAL_BALANCE_DESCRIPTION = (
    f"The user's BALANCE: the sum of everything inside the {_METRIC_CATALOG.balance.pattern} account heads ({_METRIC_CATALOG.balance.label}).\n"
    'Use this when the user asks for "balance" or "total balance" without naming another metric or\n'
    "account head. One call answers it: do not fetch other metrics for it.\n"
    "Returns: total_balance over the branches you may see, plus the amount of each branch."
)

# Columns sent to the model. The Nepali date columns are left out: dates are converted with
# get_date_info, and every extra column costs tokens on every row.
SNAPSHOT_COLUMNS = [
    "date_ad",
    "metric_name",
    "branch_code",
    "branch_name",
    "metric_value",
    "chg_day_abs",
    "chg_day_pct",
    "chg_month_abs",
    "chg_month_pct",
    "chg_yoy_abs",
    "chg_yoy_pct",
    "chg_fytd_abs",
    "chg_fytd_pct",
]
TREND_COLUMNS = [
    "date_ad",
    "head_code",
    "head_name_clean",
    "financial_category",
    "branch_code",
    "branch_name",
    "bal_current",
    "avg_30d",
    "avg_90d",
    "zscore_30d",
    "trend_direction_30d",
    "trend_slope_30d",
    "is_12m_high",
    "is_12m_low",
]

# A flow metric is a running total since Shrawan 1, so a growth rate between two of its dates is
# meaningless; its growth is the year-on-year change of the fiscal year to date.
FLOW_CAGR_REPLY = (
    "NOT_APPLICABLE: {metric} is a running total of the fiscal year (it restarts at zero on "
    "Shrawan 1), so a compound growth rate between two dates means nothing and none is given. "
    "For its growth use get_metric_totals: change_yoy compares the fiscal year to date with the "
    "same point of the previous fiscal year (on the last day of Ashadh, the whole fiscal year "
    "with the whole previous one). If change_yoy is empty, tell the user the data holds no "
    "previous fiscal year to compare with. Report only that and the fiscal-year-to-date value "
    "with its date, not the daily or monthly changes."
)

UNKNOWN_MONTH_REPLY = (
    "UNKNOWN_MONTH: '{month}' is not a Nepali month. Do not replace it with another month: "
    "tell the user it is not a month name and ask which month they mean. The months are: "
    + ", ".join(names[0].capitalize() for names in BS_MONTHS.values())
    + "."
)

# --- Helpers ---


def _is_flow_metric(metric_name: str) -> bool:
    """Whether ``config/metrics.yaml`` defines the metric as a flow (cumulative within the FY)."""
    metric = _METRIC_CATALOG.find(metric_name)
    return metric is not None and metric.kind == FLOW_KIND


def _get_user_context(config: RunnableConfig | None) -> UserContext:
    """Extract UserContext from LangGraph config.

    The user_context is injected into the graph state at entry by
    load_memory_node, and passed through config by the tool_execution_node.

    Raises PermissionError when there is none: a tool never runs unscoped.
    """
    configurable = (config or {}).get("configurable", {})
    ctx_dict = configurable.get("user_context")
    if not ctx_dict:
        raise PermissionError("No authenticated user context")
    return UserContext(
        user_id=ctx_dict["user_id"],
        full_name=ctx_dict["full_name"],
        allowed_branches=tuple(ctx_dict["allowed_branches"]),
        client_id=ctx_dict.get("client_id", ""),
        all_branches=bool(ctx_dict.get("all_branches", False)),
    )


def _data_service(ctx: UserContext) -> CopomisDataService:
    """Data service bound to the data source of the user's own client."""
    try:
        database = get_data_source_resolver().for_client(ctx.client_id)
    except UnknownDataSourceError as exc:
        raise PermissionError(str(exc)) from exc
    return CopomisDataService(db=database)


def _scoped_service(
    branch_code: str | None, config: RunnableConfig | None
) -> tuple[CopomisDataService, list[str] | None]:
    """Service for the user's client plus the validated branch filter.

    The filter is None only for all-branch users who asked for no specific branch.
    Raises PermissionError if access is denied.
    """
    ctx = _get_user_context(config)
    return _data_service(ctx), ctx.get_branch_filter_codes(branch_code)


# --- Input Schemas ---


class MetricSnapshotInput(BaseModel):
    """Input schema for metric snapshot retrieval."""

    metric_name: str = Field(
        description="Metric name (e.g. 'Total Deposits', 'Total Loans', 'Net Profit', 'Cash & Bank', 'Total Assets', 'Total Liabilities', 'Total Equity', 'Net Interest Income')."
    )
    branch_code: str | None = Field(
        default=None, description="Branch code (e.g. '001'). Null=all accessible branches."
    )
    date: str | None = Field(default=None, description="Exact date in YYYY-MM-DD format.")
    from_date: str | None = Field(default=None, description="Start date (YYYY-MM-DD) for a range.")
    to_date: str | None = Field(default=None, description="End date (YYYY-MM-DD) for a range.")


class BalanceTrendInput(BaseModel):
    """Input schema for balance trend retrieval."""

    head_code: str | None = Field(
        default=None,
        description="Account head code (e.g. '30.1' for Regular Saving, '110.1' for Business Loan). Use get_account_info to discover codes.",
    )
    financial_category: str | None = Field(
        default=None,
        description="Filter by category: 'ASSET', 'LIABILITY', 'EQUITY', 'INCOME', or 'EXPENSE'.",
    )
    branch_code: str | None = Field(default=None, description="Branch code (e.g. '001').")
    from_date: str | None = Field(default=None, description="Start date (YYYY-MM-DD).")
    to_date: str | None = Field(default=None, description="End date (YYYY-MM-DD).")


class TotalBalanceInput(BaseModel):
    """Input schema for the total balance."""

    branch_code: str | None = Field(default=None, description="Branch code (e.g. '001').")
    date: str | None = Field(
        default=None, description="Exact date (YYYY-MM-DD). Omit for the latest date."
    )


class RatioSnapshotInput(BaseModel):
    """Input schema for ratio snapshot retrieval."""

    branch_code: str | None = Field(default=None, description="Branch code (e.g. '001').")
    date: str | None = Field(default=None, description="Exact date (YYYY-MM-DD).")
    from_date: str | None = Field(default=None, description="Start date (YYYY-MM-DD).")
    to_date: str | None = Field(default=None, description="End date (YYYY-MM-DD).")


class AnomalyInput(BaseModel):
    """Input schema for anomaly retrieval."""

    date: str | None = Field(default=None, description="Exact date (YYYY-MM-DD). Null=latest.")
    from_date: str | None = Field(default=None, description="Start date (YYYY-MM-DD) for a range.")
    to_date: str | None = Field(default=None, description="End date (YYYY-MM-DD) for a range.")
    financial_category: str | None = Field(
        default=None, description="Filter by: 'ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE'."
    )
    branch_code: str | None = Field(default=None, description="Branch code.")
    min_zscore: float = Field(
        default=2.0,
        description="Minimum absolute z-score threshold (default 2.0).",
    )


class CAGRInput(BaseModel):
    """Input schema for CAGR retrieval."""

    metric_name: str = Field(description="Metric name (e.g. 'Total Deposits', 'Total Loans').")
    branch_code: str | None = Field(default=None, description="Branch code.")
    period_years: int | None = Field(
        default=None, description="Growth period: 1, 3, 5, or 10 years."
    )


class AccountInfoInput(BaseModel):
    """Input schema for account head metadata lookup."""

    head_code: str | None = Field(default=None, description="Account head code (e.g. '30.1').")
    financial_category: str | None = Field(
        default=None, description="Filter by: 'ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE'."
    )
    financial_subcategory: str | None = Field(
        default=None,
        description="Filter by subcategory (e.g. 'Deposits', 'Loans', 'Cash', 'Interest Income').",
    )
    name_contains: str | None = Field(
        default=None, description="Part of the account name, e.g. 'child' finds 30.4 CHILD SAVING."
    )


class DateInfoInput(BaseModel):
    """Input schema for date info lookup."""

    date_ad: str | None = Field(default=None, description="English date (YYYY-MM-DD) to look up.")
    date_bs: str | None = Field(
        default=None, description="Nepali BS date to look up, as YYYY-MM-DD (e.g. '2082-03-31')."
    )
    year_bs: int | None = Field(
        default=None,
        description=(
            "BS calendar year, e.g. 2082 for 'Jestha 2082' or 'Asar 2082'. Use this when the "
            "user names a month and a year."
        ),
    )
    fiscal_year_bs: str | None = Field(
        default=None,
        description=(
            "Fiscal year as 'YYYY/YY' (e.g. '2081/82'), only when the user names a fiscal year. "
            "It runs from Shrawan of its first year to Ashadh of the next."
        ),
    )
    month_name_bs: str | None = Field(
        default=None,
        description=(
            "Nepali month name in any spelling (e.g. 'Jestha', 'Asar', 'Poush'). With year_bs "
            "it returns every day of that month that has data; the row with is_month_end_bs "
            "true is the month's last day."
        ),
    )


# --- Tool Definitions ---


@tool(
    "get_metric_snapshot",
    args_schema=MetricSnapshotInput,
    description=METRIC_SNAPSHOT_DESCRIPTION,
)
def get_metric_snapshot(
    metric_name: str,
    branch_code: str | None = None,
    date: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """Pre-computed metric values; the model sees ``METRIC_SNAPSHOT_DESCRIPTION``."""
    try:
        service, validated_branches = _scoped_service(branch_code, config)
        rows = service.get_metric_snapshot(
            metric_name=metric_name,
            branch_code=validated_branches,
            date_ad=date,
            from_date=from_date,
            to_date=to_date,
            columns=SNAPSHOT_COLUMNS,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch metric snapshot: {e!s}"})


@tool("get_balance_trend", args_schema=BalanceTrendInput)
def get_balance_trend(
    head_code: str | None = None,
    financial_category: str | None = None,
    branch_code: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Fetch time-series balance data for specific account heads with rolling statistics.
    Returns: bal_current, avg_30d, avg_90d, zscore_30d, trend_direction_30d (UP/DOWN/FLAT), trend_slope_30d, is_12m_high, is_12m_low.
    Use get_account_info first to discover head_codes if needed.
    CRITICAL: NEVER use this for aggregated KPIs (e.g., "Total Deposits" or "Total Loans"). ONLY use this when analyzing a specific granular account head (e.g., head_code 30.1).
    """
    try:
        service, validated_branches = _scoped_service(branch_code, config)
        rows = service.get_balance_trend(
            head_code=head_code,
            financial_category=financial_category,
            branch_code=validated_branches,
            from_date=from_date,
            to_date=to_date,
            columns=TREND_COLUMNS,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch balance trend: {e!s}"})


@tool("get_total_balance", args_schema=TotalBalanceInput, description=TOTAL_BALANCE_DESCRIPTION)
def get_total_balance(
    branch_code: str | None = None,
    date: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """The user's balance (the balance group's sum); the model sees ``TOTAL_BALANCE_DESCRIPTION``."""
    try:
        service, validated_branches = _scoped_service(branch_code, config)
        rows = service.get_group_balance(
            TOTAL_BALANCE_GROUP, date_ad=date, branch_code=validated_branches
        )
        if not rows:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        result = {
            "definition": TOTAL_BALANCE_DEFINITION,
            "date_ad": rows[0]["date_ad"],
            "total_balance": sum(row["balance"] or 0 for row in rows),
        }
        if len(rows) > 1:
            result["by_branch"] = [
                {"branch_code": row["branch_code"], "balance": row["balance"]} for row in rows
            ]
        return json.dumps(result, default=str)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch total balance: {e!s}"})


@tool("get_ratio_snapshot", args_schema=RatioSnapshotInput)
def get_ratio_snapshot(
    branch_code: str | None = None,
    date: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Fetch pre-computed financial ratios. Use `date` for point-in-time, OR use `from_date` and `to_date` for time-series trend.
    Includes: loan_to_deposit, liquid_assets_to_deposit, borrowing_to_deposit, loan_to_assets, investment_to_assets, expense_to_income, staff_expense_ratio, interest_income_ratio, cash_to_deposit, net_interest_income.
    """
    try:
        service, validated_branches = _scoped_service(branch_code, config)
        rows = service.get_ratio_snapshot(
            branch_code=validated_branches,
            date_ad=date,
            from_date=from_date,
            to_date=to_date,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch ratio snapshot: {e!s}"})


@tool("get_anomalies", args_schema=AnomalyInput)
def get_anomalies(
    date: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    financial_category: str | None = None,
    branch_code: str | None = None,
    min_zscore: float = 2.0,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Fetch account heads with statistical anomalies (z-score outliers, 12-month highs/lows).
    Returns: head_code, bal_current, avg_30d, zscore_30d, is_12m_high, is_12m_low, anomaly_type.
    """
    try:
        service, validated_branches = _scoped_service(branch_code, config)
        rows = service.get_anomalies(
            date_ad=date,
            from_date=from_date,
            to_date=to_date,
            financial_category=financial_category,
            branch_code=validated_branches,
            min_zscore=min_zscore,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch anomalies: {e!s}"})


@tool("get_cagr", args_schema=CAGRInput)
def get_cagr(
    metric_name: str,
    branch_code: str | None = None,
    period_years: int | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Fetch compound annual growth rates (CAGR) for composite metrics.
    Returns: period_years (1/3/5/10), beginning_date_ad with beginning_value, date_ad (the
    ending day) with ending_value, and cagr_pct.
    """
    if _is_flow_metric(metric_name):
        return FLOW_CAGR_REPLY.format(metric=metric_name)
    try:
        service, validated_branches = _scoped_service(branch_code, config)
        rows = service.get_cagr(
            metric_name=metric_name,
            branch_code=validated_branches,
            period_years=period_years,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch CAGR: {e!s}"})


@tool("get_account_info", args_schema=AccountInfoInput)
def get_account_info(
    head_code: str | None = None,
    financial_category: str | None = None,
    financial_subcategory: str | None = None,
    name_contains: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Find an account head by part of its name (name_contains), or look up account head metadata: descriptions, hierarchy, financial category, and whether it is stock or flow (is_cumulative_fy).

    CRITICAL SEARCH RULES:
    1. Prefer searching by `financial_subcategory` (e.g., 'Deposits', 'Loans') WITHOUT providing a `financial_category`.
    2. The database uses non-standard mappings (e.g., Deposits are under 'OTHER', not 'LIABILITY'). Guessing the category will often result in 0 rows.
    """
    # Account metadata is not branch-sensitive, but it is read from the user's own client
    try:
        service = _data_service(_get_user_context(config))
        rows = service.get_account_head_info(
            head_code=head_code,
            financial_category=financial_category,
            financial_subcategory=financial_subcategory,
            name_contains=name_contains,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch account info: {e!s}"})


@tool("get_date_info", args_schema=DateInfoInput)
def get_date_info(
    date_ad: str | None = None,
    date_bs: str | None = None,
    year_bs: int | None = None,
    fiscal_year_bs: str | None = None,
    month_name_bs: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Convert between BS (Bikram Sambat) and AD (Gregorian) dates. Look up fiscal year and month info.
    Use this when user mentions Nepali dates, fiscal years, or BS month names.
    """
    # Any spelling of the month (Jestha, Jeth, Asar, Ashadh ...) is looked up by its number.
    month_bs = month_number(month_name_bs) if month_name_bs else None
    if month_name_bs and month_bs is None:
        return UNKNOWN_MONTH_REPLY.format(month=month_name_bs)
    # Date info is not branch-sensitive, but it is read from the user's own client
    try:
        service = _data_service(_get_user_context(config))
        rows = service.get_date_info(
            date_ad=date_ad,
            date_bs=date_bs,
            year_bs=year_bs,
            fiscal_year_bs=fiscal_year_bs,
            month_bs=month_bs,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except ValueError as e:
        return json.dumps({"error": f"INVALID_INPUT: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch date info: {e!s}"})


# --- Exported Tool List ---

copomis_tools = [
    get_metric_snapshot,
    get_balance_trend,
    get_total_balance,
    get_ratio_snapshot,
    get_anomalies,
    get_cagr,
    get_account_info,
    get_date_info,
]
