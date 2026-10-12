"""COPOMIS data tools with system-level branch access control.

SECURITY ARCHITECTURE:
- Every tool extracts `user_context` from the LangGraph RunnableConfig.
- Branch access is ENFORCED at the tool level via UserContext.validate_branch().
- Single-branch users are auto-scoped to their branch (even if AI omits branch_code).
- Multi-branch users can query any of their allowed branches.
- Unauthorized branch access raises PermissionError → returned as error to AI.
- The AI NEVER decides access — the system does.
"""

import json
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.services.copomis_data_service import CopomisDataService
from app.services.user_service import UserContext


# --- Helpers ---

def _get_user_context(config: RunnableConfig) -> UserContext | None:
    """Extract UserContext from LangGraph config.

    The user_context is injected into the graph state at entry by
    load_memory_node, and passed through config by the tool_execution_node.
    """
    configurable = config.get("configurable", {})
    ctx_dict = configurable.get("user_context")
    if not ctx_dict:
        return None
    return UserContext(
        user_id=ctx_dict["user_id"],
        full_name=ctx_dict["full_name"],
        allowed_branches=tuple(ctx_dict["allowed_branches"]),
    )


def _enforce_branch(
    branch_code: str | None, config: RunnableConfig
) -> str | None:
    """Validate and enforce branch access. Returns the validated branch_code.

    For single-branch users: auto-scopes to their branch if none specified.
    For multi-branch users: validates the requested branch against permissions.

    Raises PermissionError if access is denied.
    """
    ctx = _get_user_context(config)
    if ctx is None:
        # No user context (e.g., running from eval script without auth)
        return branch_code
    return ctx.validate_branch(branch_code)


def _enforce_branch_list(
    branch_code: str | None, config: RunnableConfig
) -> list[str] | None:
    """Get the list of branch codes to filter by.

    Returns None if no user context (backward compat).
    Otherwise returns the validated list of branches.
    """
    ctx = _get_user_context(config)
    if ctx is None:
        if branch_code:
            return [branch_code]
        return None
    return ctx.get_branch_filter_codes(branch_code)


# --- Input Schemas ---


class MetricSnapshotInput(BaseModel):
    """Input schema for metric snapshot retrieval."""

    metric_name: str = Field(
        description="Metric name (e.g. 'Total Deposits', 'Total Loans', 'Net Profit', 'Cash & Bank', 'Total Assets', 'Total Liabilities', 'Total Equity', 'Net Interest Income')."
    )
    branch_code: str | None = Field(
        default=None, description="Branch code (e.g. '001'). Null=all accessible branches."
    )
    date: str | None = Field(
        default=None, description="Exact date in YYYY-MM-DD format."
    )
    from_date: str | None = Field(
        default=None, description="Start date (YYYY-MM-DD) for a range."
    )
    to_date: str | None = Field(
        default=None, description="End date (YYYY-MM-DD) for a range."
    )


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
    branch_code: str | None = Field(
        default=None, description="Branch code (e.g. '001')."
    )
    from_date: str | None = Field(
        default=None, description="Start date (YYYY-MM-DD)."
    )
    to_date: str | None = Field(
        default=None, description="End date (YYYY-MM-DD)."
    )


class RatioSnapshotInput(BaseModel):
    """Input schema for ratio snapshot retrieval."""

    branch_code: str | None = Field(
        default=None, description="Branch code (e.g. '001')."
    )
    date: str | None = Field(
        default=None, description="Exact date (YYYY-MM-DD)."
    )
    from_date: str | None = Field(
        default=None, description="Start date (YYYY-MM-DD)."
    )
    to_date: str | None = Field(
        default=None, description="End date (YYYY-MM-DD)."
    )



class AnomalyInput(BaseModel):
    """Input schema for anomaly retrieval."""

    date: str | None = Field(
        default=None, description="Exact date (YYYY-MM-DD). Null=latest."
    )
    from_date: str | None = Field(
        default=None, description="Start date (YYYY-MM-DD) for a range."
    )
    to_date: str | None = Field(
        default=None, description="End date (YYYY-MM-DD) for a range."
    )
    financial_category: str | None = Field(
        default=None, description="Filter by: 'ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE'."
    )
    branch_code: str | None = Field(
        default=None, description="Branch code."
    )
    min_zscore: float = Field(
        default=2.0,
        description="Minimum absolute z-score threshold (default 2.0).",
    )


class CAGRInput(BaseModel):
    """Input schema for CAGR retrieval."""

    metric_name: str = Field(
        description="Metric name (e.g. 'Total Deposits', 'Total Loans')."
    )
    branch_code: str | None = Field(
        default=None, description="Branch code."
    )
    period_years: int | None = Field(
        default=None, description="Growth period: 1, 3, 5, or 10 years."
    )


class AccountInfoInput(BaseModel):
    """Input schema for account head metadata lookup."""

    head_code: str | None = Field(
        default=None, description="Account head code (e.g. '30.1')."
    )
    financial_category: str | None = Field(
        default=None, description="Filter by: 'ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE'."
    )
    financial_subcategory: str | None = Field(
        default=None,
        description="Filter by subcategory (e.g. 'Deposits', 'Loans', 'Cash', 'Interest Income').",
    )


class DateInfoInput(BaseModel):
    """Input schema for date info lookup."""

    date_ad: str | None = Field(
        default=None, description="English date (YYYY-MM-DD) to look up."
    )
    date_bs: str | None = Field(
        default=None, description="Nepali BS date string to look up."
    )
    fiscal_year_bs: str | None = Field(
        default=None, description="Fiscal year (e.g. '2081/82')."
    )
    month_name_bs: str | None = Field(
        default=None, description="Nepali month name (e.g. 'KARTIK', 'SHRAWAN')."
    )


# --- Tool Definitions ---


@tool("get_metric_snapshot", args_schema=MetricSnapshotInput)
def get_metric_snapshot(
    metric_name: str,
    branch_code: str | None = None,
    date: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Fetch pre-computed composite metric values. Use `date` for a point-in-time snapshot, OR use `from_date` and `to_date` to get a time-series trend.
    Returns: metric_value, chg_day_abs/pct, chg_month_abs/pct, chg_yoy_abs/pct, chg_fytd_abs/pct.
    When branch_code is omitted, returns data for all your accessible branches separately.
    When branch_code is specified (e.g. '001'), returns data for that specific branch only.
    Available metrics: Total Deposits, Total Loans, Total Income, Total Expenses, Cash & Bank, Total Investments, Total Borrowings, Share Capital, Reserves & Funds, Liquid Assets, Total Liabilities, Total Assets, Total Equity, Net Interest Income, Net Profit.
    CRITICAL: ONLY use this for these high-level aggregated KPIs.
    """
    service = CopomisDataService()
    try:
        validated_branches = _enforce_branch_list(branch_code, config or {})
        rows = service.get_metric_snapshot(
            metric_name=metric_name,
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
    service = CopomisDataService()
    try:
        validated_branches = _enforce_branch_list(branch_code, config or {})
        rows = service.get_balance_trend(
            head_code=head_code,
            financial_category=financial_category,
            branch_code=validated_branches,
            from_date=from_date,
            to_date=to_date,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except PermissionError as e:
        return json.dumps({"error": f"ACCESS_DENIED: {e!s}"})
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch balance trend: {e!s}"})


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
    service = CopomisDataService()
    try:
        validated_branches = _enforce_branch_list(branch_code, config or {})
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
    service = CopomisDataService()
    try:
        validated_branches = _enforce_branch_list(branch_code, config or {})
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
    Returns: period_years (1/3/5/10), beginning_value, ending_value, cagr_pct.
    """
    service = CopomisDataService()
    try:
        validated_branches = _enforce_branch_list(branch_code, config or {})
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
) -> str:
    """
    Look up account head metadata: descriptions, hierarchy, financial category, and whether it is stock or flow (is_cumulative_fy).
    
    CRITICAL SEARCH RULES:
    1. Prefer searching by `financial_subcategory` (e.g., 'Deposits', 'Loans') WITHOUT providing a `financial_category`.
    2. The database uses non-standard mappings (e.g., Deposits are under 'OTHER', not 'LIABILITY'). Guessing the category will often result in 0 rows.
    """
    # Account metadata is not branch-sensitive — no access control needed
    service = CopomisDataService()
    try:
        rows = service.get_account_head_info(
            head_code=head_code,
            financial_category=financial_category,
            financial_subcategory=financial_subcategory,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch account info: {e!s}"})


@tool("get_date_info", args_schema=DateInfoInput)
def get_date_info(
    date_ad: str | None = None,
    date_bs: str | None = None,
    fiscal_year_bs: str | None = None,
    month_name_bs: str | None = None,
) -> str:
    """
    Convert between BS (Bikram Sambat) and AD (Gregorian) dates. Look up fiscal year and month info.
    Use this when user mentions Nepali dates, fiscal years, or BS month names.
    """
    # Date info is not branch-sensitive — no access control needed
    service = CopomisDataService()
    try:
        rows = service.get_date_info(
            date_ad=date_ad,
            date_bs=date_bs,
            fiscal_year_bs=fiscal_year_bs,
            month_name_bs=month_name_bs,
        )

        if not rows or len(rows) == 0:
            return "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. You MUST explicitly tell the user that the data is missing or unavailable."
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch date info: {e!s}"})



# --- Exported Tool List ---

copomis_tools = [
    get_metric_snapshot,
    get_balance_trend,
    get_ratio_snapshot,
    get_anomalies,
    get_cagr,
    get_account_info,
    get_date_info,
]
