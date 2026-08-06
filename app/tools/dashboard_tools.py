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
    branch_code: Optional[str] = Field(
        default=None,
        description="Branch code to filter by (e.g., '001'). If null, returns all branches."
    )
    month_code: Optional[str] = Field(
        default=None,
        description="Exact Nepali calendar month code for point lookup (e.g., '2080/03')."
    )
    from_month: Optional[str] = Field(
        default=None,
        description="Start of month range in Nepali calendar, inclusive (e.g., '2079/04')."
    )
    to_month: Optional[str] = Field(
        default=None,
        description="End of month range in Nepali calendar, inclusive (e.g., '2080/03')."
    )
    complete_only: bool = Field(
        default=True,
        description="If true, excludes the current incomplete month. Set false only if the user explicitly asks about the current partial month."
    )


class MonthlyStockInput(BaseDashboardInput):
    """Input schema for monthly stock data retrieval."""
    branch_code: Optional[str] = Field(
        default=None,
        description="Branch code to filter by (e.g., '001')."
    )
    month_code: Optional[str] = Field(
        default=None,
        description="Exact Nepali calendar month code (e.g., '2080/03')."
    )
    from_month: Optional[str] = Field(
        default=None,
        description="Start of month range, inclusive (e.g., '2079/04')."
    )
    to_month: Optional[str] = Field(
        default=None,
        description="End of month range, inclusive (e.g., '2080/03')."
    )


class MonthlyStockChangeInput(BaseDashboardInput):
    """Input schema for monthly stock change retrieval."""
    branch_code: Optional[str] = Field(
        default=None,
        description="Branch code to filter by (e.g., '001')."
    )
    month_code: Optional[str] = Field(
        default=None,
        description="Exact Nepali calendar month code (e.g., '2080/03')."
    )
    from_month: Optional[str] = Field(
        default=None,
        description="Start of month range, inclusive (e.g., '2079/04')."
    )
    to_month: Optional[str] = Field(
        default=None,
        description="End of month range, inclusive (e.g., '2080/03')."
    )


class YTDFlowInput(BaseDashboardInput):
    """Input schema for fiscal year-to-date flow retrieval."""
    branch_code: Optional[str] = Field(
        default=None,
        description="Branch code to filter by (e.g., '001')."
    )
    month_code: Optional[str] = Field(
        default=None,
        description="Exact Nepali calendar month code (e.g., '2080/03')."
    )
    fiscal_year: Optional[str] = Field(
        default=None,
        description=(
            "Nepali fiscal year to filter by (e.g., '2079'). "
            "Fiscal year runs from month 04 (Shrawan) to month 03 (Ashad). "
            "So fiscal year '2079' covers months 2079/04 through 2080/03."
        )
    )


class DailySnapshotInput(BaseDashboardInput):
    """Input schema for daily stock snapshot retrieval."""
    branch_code: Optional[str] = Field(
        default=None,
        description="Branch code to filter by (e.g., '001')."
    )
    start_date: Optional[str] = Field(
        default=None,
        description="Start date in English/Gregorian calendar, inclusive (YYYY-MM-DD, e.g., '2023-06-21')."
    )
    end_date: Optional[str] = Field(
        default=None,
        description="End date in English/Gregorian calendar, inclusive (YYYY-MM-DD, e.g., '2023-06-25')."
    )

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
    Retrieves MONTHLY FLOW metrics: total disbursement, total recovery, total NPL,
    new member count, dropout member count, and profit/loss.

    Flow data represents PERIOD TOTALS for each specific month.
    You CAN safely SUM flow values across months for multi-month totals.

    Use this for questions like:
    - "How much was disbursed in 2080/01?"
    - "Show me recovery trend for last 6 months"
    - "Compare disbursement between branch 001 and 002"
    - "Total NPL for the fiscal year"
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
    Retrieves MONTHLY STOCK metrics: loan outstanding, collateral loan, and non-collateral loan.

    Stock data represents POINT-IN-TIME BALANCES at the end of each month.
    NEVER sum stock values across months. Use the latest month for 'current' queries.
    You CAN sum stock values across branches for a given month.

    Use this for questions like:
    - "What is the current loan outstanding?"
    - "What was collateral loan in 2079/10?"
    - "Show me loan outstanding trend over the last year"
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
    Retrieves MONTH-OVER-MONTH CHANGES in stock metrics.
    Includes previous month values, absolute change, and percentage change
    for loan outstanding, collateral loan, and non-collateral loan.

    Use this for questions like:
    - "How much did loan outstanding grow last month?"
    - "Show me the growth rate of collateral loans over the year"
    - "Which month had the biggest increase in non-collateral loans?"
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
    Retrieves FISCAL YEAR-TO-DATE cumulative flow totals.
    Includes both individual month values AND running YTD sums for
    disbursement, recovery, NPL, and profit/loss.

    The Nepali fiscal year runs from month 04 (Shrawan) to month 03 (Ashad).
    For example, fiscal year '2079' covers months 2079/04 through 2080/03.

    Use this for questions like:
    - "What is the YTD total disbursement?"
    - "Total recovery so far this fiscal year?"
    - "Show me cumulative profit/loss by month for FY 2079"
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
    Retrieves DAILY STOCK snapshots from the count table: member counts (total, male, female),
    deposit count, borrower count, employee counts (male, female, total), center count,
    group count, and deposit amounts (saving, recurring, fixed).

    All values are STOCK (point-in-time snapshots as of each date).
    NEVER sum stock values across dates. Use the latest date for 'current' state.

    Use this for questions like:
    - "Show me member count trend from June 21 to June 25"
    - "When did borrower count exceed 300?"
    - "How many employees did we have on 2023-06-21?"
    - "Compare male vs female members over the last week"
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
    Retrieves the LATEST (most recent) daily snapshot per branch.
    Returns current member counts, employee counts, deposit amounts, etc.

    This is the fastest way to answer 'current state' questions.

    Use this for questions like:
    - "How many members do we have right now?"
    - "What is the current saving deposit amount?"
    - "Current total employee count across all branches?"
    - "How many centers and groups do we have?"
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
    Bidirectional tool to convert between Nepali and English calendars.
    
    CRITICAL: Daily snapshot tools require exact English (Gregorian) dates (YYYY-MM-DD).
    If the user asks for daily data using a Nepali month or date, you MUST use this tool FIRST to translate it.
    
    - Pass `nepali_month` (e.g. '2082/02') to get the English start and end dates for that month.
    - Pass `nepali_date` (e.g. '2082/02/15') to get the exact English date.
    - Pass `english_date` (e.g. '2023-06-21') to get the exact Nepali date.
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
    Retrieves metadata about available data coverage: what date ranges and month ranges
    exist for each branch, and how many data points are available.

    ALWAYS call this tool FIRST if you are unsure what data is available,
    what branches exist, or what time periods are covered.

    Use this for questions like:
    - "What data do we have?"
    - "What branches are in the system?"
    - "What is the date range of available data?"
    - "How many months of data do we have for branch 001?"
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
