import json
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from typing import Optional
from app.services.dashboard_data_service import DashboardDataService


#  Pydantic Schemas for Tool Arguments                                    #

import re
from datetime import datetime
from pydantic import BaseModel, Field, field_validator

class BaseDashboardInput(BaseModel):
    @field_validator("branch_code", mode="before", check_fields=False)
    @classmethod
    def clean_branch_code(cls, v: Optional[str]) -> Optional[str]:
        if v:
            v = re.sub(r'(?i)^(br|branch)[-\s]*', '', str(v)).strip()
        return v

    @field_validator("month_code", "from_month", "to_month", mode="before", check_fields=False)
    @classmethod
    def clean_month_code(cls, v: Optional[str]) -> Optional[str]:
        if v:
            v = str(v).replace("-", "/").replace(".", "/")
            parts = v.split("/")
            if len(parts) == 2 and len(parts[1]) == 1:
                v = f"{parts[0]}/0{parts[1]}"
        return v

class CalendarConversionInput(BaseModel):
    """Input schema for bidirectional date conversion."""
    nepali_month: Optional[str] = Field(default=None, description="Nepali month (YYYY/MM) to convert to English date range.")
    nepali_date: Optional[str] = Field(default=None, description="Exact Nepali date (YYYY/MM/DD) to convert to English.")
    english_date: Optional[str] = Field(default=None, description="Exact English date (YYYY-MM-DD) to convert to Nepali.")


class MonthlyFlowInput(BaseDashboardInput):
    """Input schema for monthly flow data retrieval."""
    branch_code: Optional[str] = Field(default=None, description="Branch code (e.g. '001'). Null=all.")
    month_code: Optional[str] = Field(default=None, description="Exact Nepali month (YYYY/MM).")
    from_month: Optional[str] = Field(default=None, description="Start Nepali month (YYYY/MM).")
    to_month: Optional[str] = Field(default=None, description="End Nepali month (YYYY/MM).")
    complete_only: bool = Field(default=True, description="If true, excludes current incomplete month.")


class MonthlyStockInput(BaseDashboardInput):
    """Input schema for monthly stock data retrieval."""
    branch_code: Optional[str] = Field(default=None, description="Branch code (e.g. '001').")
    month_code: Optional[str] = Field(default=None, description="Exact Nepali month (YYYY/MM).")
    from_month: Optional[str] = Field(default=None, description="Start Nepali month (YYYY/MM).")
    to_month: Optional[str] = Field(default=None, description="End Nepali month (YYYY/MM).")


class MonthlyStockChangeInput(BaseDashboardInput):
    """Input schema for monthly stock change retrieval."""
    branch_code: Optional[str] = Field(default=None, description="Branch code (e.g. '001').")
    month_code: Optional[str] = Field(default=None, description="Exact Nepali month (YYYY/MM).")
    from_month: Optional[str] = Field(default=None, description="Start Nepali month (YYYY/MM).")
    to_month: Optional[str] = Field(default=None, description="End Nepali month (YYYY/MM).")


class YTDFlowInput(BaseDashboardInput):
    """Input schema for fiscal year-to-date flow retrieval."""
    branch_code: Optional[str] = Field(default=None, description="Branch code (e.g. '001').")
    month_code: Optional[str] = Field(default=None, description="Exact Nepali month (YYYY/MM).")
    fiscal_year: Optional[str] = Field(default=None, description="Nepali fiscal year (e.g. '2079').")


class DailySnapshotInput(BaseDashboardInput):
    """Input schema for daily stock snapshot retrieval."""
    branch_code: Optional[str] = Field(default=None, description="Branch code (e.g. '001').")
    start_date: Optional[str] = Field(default=None, description="Start exact English date (YYYY-MM-DD).")
    end_date: Optional[str] = Field(default=None, description="End exact English date (YYYY-MM-DD).")

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def validate_english_dates(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
            
        v_str = str(v).strip()
        # If it looks like a Nepali date, we still have to block it because it can't be auto-corrected to English without a DB call
        if v_str.startswith("207") or v_str.startswith("208"):
            raise ValueError("Daily snapshot tools require English dates. Use 'convert_calendar_date' first for Nepali dates.")
            
        try:
            from dateutil import parser
            # This will intelligently parse formats like MM-DD-YYYY, DD/MM/YYYY, etc.
            parsed_date = parser.parse(v_str)
            return parsed_date.strftime("%Y-%m-%d")
        except Exception:
            # If the LLM passes literal garbage like '{start_date}', silently ignore the filter instead of crashing
            return None


class CurrentSnapshotInput(BaseDashboardInput):
    """Input schema for current (latest) daily snapshot retrieval."""
    branch_code: Optional[str] = Field(
        default=None,
        description="Branch code to filter by (e.g., '001'). If null, returns latest snapshot for ALL branches."
    )


class DataCoverageInput(BaseDashboardInput):
    """Input schema for data coverage metadata retrieval."""
    branch_code: Optional[str] = Field(
        default=None,
        description="Branch code to filter by (e.g., '001'). If null, returns coverage for all branches."
    )


#  Tool Definitions                                                       #

@tool("get_monthly_flow_data", args_schema=MonthlyFlowInput)
def get_monthly_flow_data(
    branch_code: Optional[str] = None,
    month_code: Optional[str] = None,
    from_month: Optional[str] = None,
    to_month: Optional[str] = None,
    complete_only: bool = True,
) -> str:
    """
    Fetch monthly FLOW metrics.
    Returns: total disbursement, total recovery, total NPL, new member count, dropout member count, profit/loss.
    When to use: For PERIOD TOTALS of these specific metrics during a month. You CAN sum these across months.
    """
    service = DashboardDataService()
    try:
        rows = service.get_monthly_flow(
            branch_code=branch_code,
            month_code=month_code,
            from_month=from_month,
            to_month=to_month,
            complete_only=complete_only,
        )
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch monthly flow data: {str(e)}"})


@tool("get_monthly_stock_data", args_schema=MonthlyStockInput)
def get_monthly_stock_data(
    branch_code: Optional[str] = None,
    month_code: Optional[str] = None,
    from_month: Optional[str] = None,
    to_month: Optional[str] = None,
) -> str:
    """
    Fetch monthly STOCK metrics.
    Returns: loan outstanding, collateral loan, non-collateral loan.
    When to use: For POINT-IN-TIME BALANCES of loans at the end of a month. Do NOT sum across months. Use latest month for current.
    """
    service = DashboardDataService()
    try:
        rows = service.get_monthly_stock(
            branch_code=branch_code,
            month_code=month_code,
            from_month=from_month,
            to_month=to_month,
        )
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch monthly stock data: {str(e)}"})


@tool("get_monthly_stock_changes", args_schema=MonthlyStockChangeInput)
def get_monthly_stock_changes(
    branch_code: Optional[str] = None,
    month_code: Optional[str] = None,
    from_month: Optional[str] = None,
    to_month: Optional[str] = None,
) -> str:
    """
    Fetch MONTH-OVER-MONTH CHANGES in stock metrics.
    Returns: absolute and percentage growth/shrinkage for loan outstanding, collateral loan, non-collateral loan.
    """
    service = DashboardDataService()
    try:
        rows = service.get_monthly_stock_change(
            branch_code=branch_code,
            month_code=month_code,
            from_month=from_month,
            to_month=to_month,
        )
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch stock change data: {str(e)}"})


@tool("get_ytd_flow_data", args_schema=YTDFlowInput)
def get_ytd_flow_data(
    branch_code: Optional[str] = None,
    month_code: Optional[str] = None,
    fiscal_year: Optional[str] = None,
) -> str:
    """
    Fetch FISCAL YTD cumulative flow totals.
    Returns: YTD sums for disbursement, recovery, NPL, and profit/loss (from Shrawan/04 up to month_code).
    """
    service = DashboardDataService()
    try:
        rows = service.get_monthly_flow_cumulative(
            branch_code=branch_code,
            month_code=month_code,
            fiscal_year=fiscal_year,
        )
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch YTD flow data: {str(e)}"})


@tool("get_daily_snapshot", args_schema=DailySnapshotInput)
def get_daily_snapshot(
    branch_code: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> str:
    """
    Fetch daily STOCK snapshots.
    Returns: member counts (total/male/female), borrower count, employee counts, center/group counts, and DEPOSIT amounts (saving, recurring, fixed).
    When to use: For exact daily numbers or DEPOSIT data. Requires English dates (YYYY-MM-DD). Do NOT sum across dates.
    """
    service = DashboardDataService()
    try:
        rows = service.get_daily_stock(
            branch_code=branch_code,
            start_date=start_date,
            end_date=end_date,
        )
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch daily snapshot data: {str(e)}"})


@tool("get_current_snapshot", args_schema=CurrentSnapshotInput)
def get_current_snapshot(
    branch_code: Optional[str] = None,
) -> str:
    """
    Fetch the LATEST daily snapshot per branch.
    Returns: current member counts, employee counts, and DEPOSIT amounts (saving, recurring, fixed).
    When to use: Best for answering 'current state' questions right now without needing a date.
    """
    service = DashboardDataService()
    try:
        rows = service.get_daily_current(branch_code=branch_code)
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch current snapshot: {str(e)}"})


@tool("convert_calendar_date", args_schema=CalendarConversionInput)
def convert_calendar_date(
    nepali_month: Optional[str] = None,
    nepali_date: Optional[str] = None,
    english_date: Optional[str] = None
) -> str:
    """
    Translate Nepali dates (YYYY/MM) to English (YYYY-MM-DD). Use BEFORE calling daily tools if user provides a Nepali date.
    """
    service = DashboardDataService()
    try:
        result = service.convert_calendar_date(
            nepali_month=nepali_month,
            nepali_date=nepali_date,
            english_date=english_date
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to convert date: {str(e)}"})


@tool("get_data_coverage", args_schema=DataCoverageInput)
def get_data_coverage(
    branch_code: Optional[str] = None,
) -> str:
    """
    Fetch metadata about available date ranges and branch coverage. Use if data is missing or you want to know what exists.
    """
    service = DashboardDataService()
    try:
        rows = service.get_coverage(branch_code=branch_code)
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to fetch data coverage: {str(e)}"})


#  Exported Tool List                                                     #

dashboard_tools = [
    get_data_coverage,
    convert_calendar_date,
    get_monthly_flow_data,
    get_monthly_stock_data,
    get_monthly_stock_changes,
    get_ytd_flow_data,
    get_daily_snapshot,
    get_current_snapshot,
]
