import re
from typing import Any

from sqlalchemy import text

from app.logger.console import ConsoleLogger
from app.services.database_service import DatabaseService

logger = ConsoleLogger(name="Dashboard_Data_Service")

# Strict input validation patterns for defense-in-depth
_BRANCH_CODE_PATTERN = re.compile(r"^[A-Za-z0-9]{1,10}$")
_MONTH_CODE_PATTERN = re.compile(r"^\d{4}/\d{2}$")
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FISCAL_YEAR_PATTERN = re.compile(r"^\d{4}$")


class DashboardDataService:
    """
    Repository layer for dashboard analytics views.
    Executes parameterized read-only queries against pre-built SQL Server views
    that handle deduplication and stock/flow separation internally.

    This service does NOT generate arbitrary SQL. All queries are structured templates
    with validated bind parameters against known views.
    """

    DEFAULT_LIMIT = 50
    MAX_LIMIT = 200

    def __init__(self, db: DatabaseService | None = None) -> None:
        self.db = db or DatabaseService()

    #  Input Validation Helpers                                           #

    def _validate_branch_code(self, branch_code: str | None) -> None:
        """Validate branch code format (alphanumeric, 1-10 chars)."""
        if branch_code is not None and not _BRANCH_CODE_PATTERN.match(branch_code):
            raise ValueError(
                f"Invalid branch_code format: '{branch_code}'. Expected alphanumeric, 1-10 characters."
            )

    def _validate_month_code(self, month_code: str | None) -> None:
        """Validate Nepali month code format (YYYY/MM)."""
        if month_code is not None and not _MONTH_CODE_PATTERN.match(month_code):
            raise ValueError(
                f"Invalid month_code format: '{month_code}'. Expected 'YYYY/MM' (e.g., '2080/03')."
            )

    def _validate_date(self, date_str: str | None) -> None:
        """Validate English date string format (YYYY-MM-DD)."""
        if date_str is not None and not _DATE_PATTERN.match(date_str):
            raise ValueError(
                f"Invalid date format: '{date_str}'. Expected 'YYYY-MM-DD' (e.g., '2023-06-21')."
            )

    def _validate_fiscal_year(self, fiscal_year: str | None) -> None:
        """Validate fiscal year format (4-digit year)."""
        if fiscal_year is not None and not _FISCAL_YEAR_PATTERN.match(fiscal_year):
            raise ValueError(
                f"Invalid fiscal_year format: '{fiscal_year}'. Expected 4-digit year (e.g., '2079')."
            )

    def _clamp_limit(self, limit: int) -> int:
        """Clamp result limit to safe bounds."""
        return max(1, min(limit, self.MAX_LIMIT))

    def _build_select_clause(self, columns: list[str] | None) -> str:
        if not columns:
            return "*"
        clean_cols = [c for c in columns if re.match(r"^[A-Za-z0-9_]+$", c)]
        return ", ".join(clean_cols) if clean_cols else "*"

    #  Query Execution                                                    #

    def _execute(
        self, query_str: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Execute a parameterized query using the composed DatabaseService engine."""
        try:
            with self.db.engine.connect() as conn:
                result = conn.execute(text(query_str), params or {})
                if result.returns_rows:
                    return [dict(row._mapping) for row in result]
                return []
        except Exception as e:
            logger.error(
                "Dashboard query execution failed",
                metadata={"error": str(e), "query": query_str},
            )
            raise

    #  Monthly Flow (dump table — flow columns)                           #

    def get_monthly_flow(
        self,
        branch_code: str | None = None,
        month_code: str | None = None,
        from_month: str | None = None,
        to_month: str | None = None,
        complete_only: bool = True,
        limit: int = DEFAULT_LIMIT,
        columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retrieve monthly flow data (disbursement, recovery, NPL, member changes, profit/loss).
        Flow = period totals. Safe to SUM across months.
        """
        self._validate_branch_code(branch_code)
        self._validate_month_code(month_code)
        self._validate_month_code(from_month)
        self._validate_month_code(to_month)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if branch_code:
            conditions.append("BRANCH_CODE = :branch_code")
            params["branch_code"] = branch_code
        if month_code:
            conditions.append("MONTH_CODE = :month_code")
            params["month_code"] = month_code
        if from_month:
            conditions.append("MONTH_CODE >= :from_month")
            params["from_month"] = from_month
        if to_month:
            conditions.append("MONTH_CODE <= :to_month")
            params["to_month"] = to_month
        if complete_only:
            conditions.append("IS_MONTH_COMPLETED = 1")

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        select_clause = self._build_select_clause(columns)
        query = f"SELECT TOP {limit} {select_clause} FROM v_monthly_flow{where_clause} ORDER BY MONTH_CODE DESC, BRANCH_CODE"

        logger.info(
            "Fetching monthly flow data",
            metadata={"filters": params, "complete_only": complete_only},
        )
        return self._execute(query, params)

    #  Monthly Stock (dump table — stock columns)                         #

    def get_monthly_stock(
        self,
        branch_code: str | None = None,
        month_code: str | None = None,
        from_month: str | None = None,
        to_month: str | None = None,
        limit: int = DEFAULT_LIMIT,
        columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retrieve monthly stock data (loan outstanding, collateral loan, non-collateral loan).
        Stock = point-in-time balances. NEVER sum across months.
        """
        self._validate_branch_code(branch_code)
        self._validate_month_code(month_code)
        self._validate_month_code(from_month)
        self._validate_month_code(to_month)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if branch_code:
            conditions.append("BRANCH_CODE = :branch_code")
            params["branch_code"] = branch_code
        if month_code:
            conditions.append("MONTH_CODE = :month_code")
            params["month_code"] = month_code
        if from_month:
            conditions.append("MONTH_CODE >= :from_month")
            params["from_month"] = from_month
        if to_month:
            conditions.append("MONTH_CODE <= :to_month")
            params["to_month"] = to_month

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        select_clause = self._build_select_clause(columns)
        query = f"SELECT TOP {limit} {select_clause} FROM v_monthly_stock{where_clause} ORDER BY MONTH_CODE DESC, BRANCH_CODE"

        logger.info("Fetching monthly stock data", metadata={"filters": params})
        return self._execute(query, params)

    #  Monthly Stock Change (month-over-month deltas)                     #

    def get_monthly_stock_change(
        self,
        branch_code: str | None = None,
        month_code: str | None = None,
        from_month: str | None = None,
        to_month: str | None = None,
        limit: int = DEFAULT_LIMIT,
        columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retrieve month-over-month stock changes (absolute change + percentage change).
        Includes previous month values for comparison.
        """
        self._validate_branch_code(branch_code)
        self._validate_month_code(month_code)
        self._validate_month_code(from_month)
        self._validate_month_code(to_month)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if branch_code:
            conditions.append("BRANCH_CODE = :branch_code")
            params["branch_code"] = branch_code
        if month_code:
            conditions.append("MONTH_CODE = :month_code")
            params["month_code"] = month_code
        if from_month:
            conditions.append("MONTH_CODE >= :from_month")
            params["from_month"] = from_month
        if to_month:
            conditions.append("MONTH_CODE <= :to_month")
            params["to_month"] = to_month

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        select_clause = self._build_select_clause(columns)
        query = f"SELECT TOP {limit} {select_clause} FROM v_monthly_stock_change{where_clause} ORDER BY MONTH_CODE DESC, BRANCH_CODE"

        logger.info("Fetching monthly stock changes", metadata={"filters": params})
        return self._execute(query, params)

    #  Monthly Flow Cumulative (fiscal YTD running totals)                #

    def get_monthly_flow_cumulative(
        self,
        branch_code: str | None = None,
        month_code: str | None = None,
        fiscal_year: str | None = None,
        limit: int = DEFAULT_LIMIT,
        columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retrieve fiscal-year-to-date cumulative flow totals.
        Includes both individual month values and YTD running sums.
        Fiscal year runs from month 04 (Shrawan) to 03 (Ashad).
        """
        self._validate_branch_code(branch_code)
        self._validate_month_code(month_code)
        self._validate_fiscal_year(fiscal_year)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if branch_code:
            conditions.append("BRANCH_CODE = :branch_code")
            params["branch_code"] = branch_code
        if month_code:
            conditions.append("MONTH_CODE = :month_code")
            params["month_code"] = month_code
        if fiscal_year:
            conditions.append("FISCAL_YEAR = :fiscal_year")
            params["fiscal_year"] = fiscal_year

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        select_clause = self._build_select_clause(columns)
        query = f"SELECT TOP {limit} {select_clause} FROM v_monthly_flow_cumulative{where_clause} ORDER BY MONTH_CODE DESC, BRANCH_CODE"

        logger.info("Fetching cumulative flow data", metadata={"filters": params})
        return self._execute(query, params)

    #  Date Conversion                                                    #

    def convert_calendar_date(
        self,
        nepali_month: str | None = None,
        nepali_date: str | None = None,
        english_date: str | None = None,
    ) -> dict[str, Any]:
        """
        Bidirectional calendar conversion using DATE_TABLE.
        """
        if nepali_month:
            self._validate_month_code(nepali_month)
            query = "SELECT MIN(ENG_DATE) AS start_date, MAX(ENG_DATE) AS end_date FROM DATE_TABLE WHERE NEP_DATE LIKE :pattern"
            res = self._execute(query, {"pattern": f"{nepali_month}/%"})
            if not res or res[0].get("start_date") is None:
                return {"error": f"No mapping found for Nepali month {nepali_month}"}
            return {
                "english_start_date": str(res[0]["start_date"]),
                "english_end_date": str(res[0]["end_date"]),
            }

        elif nepali_date:
            query = "SELECT ENG_DATE FROM DATE_TABLE WHERE NEP_DATE = :ndate"
            res = self._execute(query, {"ndate": nepali_date})
            if not res:
                return {"error": f"No mapping found for Nepali date {nepali_date}"}
            return {"english_date": str(res[0]["ENG_DATE"])}

        elif english_date:
            query = "SELECT NEP_DATE FROM DATE_TABLE WHERE ENG_DATE = :edate"
            res = self._execute(query, {"edate": english_date})
            if not res:
                return {"error": f"No mapping found for English date {english_date}"}
            nd = res[0]["NEP_DATE"]
            return {
                "nepali_date": nd,
                "nepali_month": nd[:7],  # e.g. "2082/02/15" -> "2082/02"
            }

        return {"error": "Must provide exactly one parameter to convert."}

    #  Daily Stock (count table — full history)                           #

    def get_daily_stock(
        self,
        branch_code: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = DEFAULT_LIMIT,
        columns: list[str] | None = None,
        as_of_mode: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Retrieve daily stock snapshots (member counts, deposits, employees, centers, groups).
        All values are stock (point-in-time). NEVER sum across dates.
        """
        self._validate_branch_code(branch_code)
        self._validate_date(start_date)
        self._validate_date(end_date)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if as_of_mode and end_date:
            select_clause = self._build_select_clause(columns)
            where_branch = "AND BRANCH_CODE = :branch_code" if branch_code else ""
            query = f"""
            SELECT {select_clause} FROM (
                SELECT *, ROW_NUMBER() OVER(PARTITION BY BRANCH_CODE ORDER BY DATA_AS_OF_DATE_ENG DESC) as rn
                FROM v_daily_stock
                WHERE DATA_AS_OF_DATE_ENG <= :end_date {where_branch}
            ) t WHERE rn = 1
            """
            params["end_date"] = end_date
            if branch_code:
                params["branch_code"] = branch_code
        else:
            if branch_code:
                conditions.append("BRANCH_CODE = :branch_code")
                params["branch_code"] = branch_code
            if start_date:
                conditions.append("DATA_AS_OF_DATE_ENG >= :start_date")
                params["start_date"] = start_date
            if end_date:
                conditions.append("DATA_AS_OF_DATE_ENG <= :end_date")
                params["end_date"] = end_date

            where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
            select_clause = self._build_select_clause(columns)
            query = f"SELECT TOP {limit} {select_clause} FROM v_daily_stock{where_clause} ORDER BY DATA_AS_OF_DATE_ENG DESC, BRANCH_CODE"

        logger.info("Fetching daily stock snapshots", metadata={"filters": params})
        return self._execute(query, params)

    #  Daily Current (latest snapshot per branch)                         #

    def get_daily_current(
        self,
        branch_code: str | None = None,
        columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retrieve the latest (most recent) daily snapshot per branch.
        Returns current-state values for all count-based metrics.
        """
        self._validate_branch_code(branch_code)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if branch_code:
            conditions.append("BRANCH_CODE = :branch_code")
            params["branch_code"] = branch_code

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        select_clause = self._build_select_clause(columns)
        query = f"SELECT {select_clause} FROM v_daily_current{where_clause} ORDER BY BRANCH_CODE"

        logger.info("Fetching current daily snapshot", metadata={"filters": params})
        return self._execute(query, params)

    #  Coverage (metadata / data availability)                            #

    def get_coverage(
        self,
        branch_code: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retrieve data coverage metadata dynamically from the existing views.
        """
        self._validate_branch_code(branch_code)

        where = ""
        params = {}
        if branch_code:
            where = "WHERE BRANCH_CODE = :branch_code"
            params["branch_code"] = branch_code

        # We query the MIN and MAX dates from the actual views instead of relying on a pre-built v_coverage view.
        # We cast the MIN/MAX results to VARCHAR to ensure the UNION ALL doesn't fail due to type mismatch (DATE vs VARCHAR).
        query = f"""
        SELECT 
            'monthly_flow' AS data_type, 
            CAST(MIN(MONTH_CODE) AS VARCHAR) AS min_val, 
            CAST(MAX(MONTH_CODE) AS VARCHAR) AS max_val, 
            COUNT(*) AS record_count 
        FROM v_monthly_flow {where}
        UNION ALL
        SELECT 
            'daily_stock' AS data_type, 
            CAST(MIN(DATA_AS_OF_DATE_ENG) AS VARCHAR) AS min_val, 
            CAST(MAX(DATA_AS_OF_DATE_ENG) AS VARCHAR) AS max_val, 
            COUNT(*) AS record_count 
        FROM v_daily_stock {where}
        """

        logger.info(
            "Fetching data coverage metadata dynamically", metadata={"filters": params}
        )
        return self._execute(query, params)
