"""Read-only data access over the COPOMIS SQL Server star-schema views and dimensions.

``CopomisDataService`` is the repository layer for the pre-built views ``vw_MetricSnapshot``,
``vw_BalanceTrend``, ``vw_RatioSnapshot``, ``vw_Anomalies`` and ``vw_CAGR`` and the dimensions
``DIM_ACCOUNT_HEAD`` and ``DIM_DATE``. Each ``get_*`` method validates its inputs (branch codes,
``YYYY-MM-DD`` dates, head codes), clamps ``limit`` to ``MAX_LIMIT``, builds a parameterized
``SELECT TOP n`` with bound values, and returns rows as dicts. View and table names are fixed in
code, requested columns must match ``[A-Za-z0-9_]+`` (invalid ones are dropped, and none valid
means ``*``), and ``limit`` is an int, so nothing user-controlled is interpolated into SQL.

Tenancy and isolation: this class does NOT decide which branches a user may see. The caller
(the agent tools) must resolve the allowed branches through ``UserContext`` and pass them as
``branch_code``; the data source (engine) is chosen per client by the injected
``DatabaseService``. Calling a method with no branch returns data for every branch in that
data source.

``get_dynamic_anchor_date`` returns the latest ``date_ad`` in ``vw_MetricSnapshot`` (used by
prompts as "today") and ``get_data_range_note`` a sentence with the first and last date that have
data (also put in the prompts). Both share one lookup with a TTL cache of ``CACHE_TTL_SECONDS``; if the database is unavailable it
falls back to the system date and does not cache that fallback.

Depends on:
    - ``app.config``: ``get_settings`` for the cache TTL.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``app.services.database_service``: ``DatabaseService`` engine provider.
    - ``sqlalchemy``: ``text`` with bound parameters.

Used by:
    - ``app.tools.copomis_tools``: builds a service per user context and calls ``get_*``.
    - ``app.prompts.anomaly_prompt``, ``balance_prompt``, ``classifier_prompt``,
      ``comparison_prompt``, ``date_resolver_prompt``, ``ratio_prompt``,
      ``report_orchestrator_prompt``, ``trend_prompt``, ``validation_prompt``: call
      ``get_dynamic_anchor_date`` when building prompts.
    - ``tests/test_tenancy.py``: patched with a fake service.

Notes:
    - The anchor date cache is a process-wide global with no lock.
"""

import re
import time
from datetime import datetime
from typing import Any

from sqlalchemy import text

from app.config import get_settings
from app.logger.console import ConsoleLogger
from app.services.database_service import DatabaseService

logger = ConsoleLogger(name="COPOMIS_Data_Service")

# Input validation patterns
_BRANCH_CODE_PATTERN = re.compile(r"^[A-Za-z0-9]{1,10}$")
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HEAD_CODE_PATTERN = re.compile(r"^[A-Za-z0-9.%]{1,20}$")
_GROUP_CODE_PATTERN = re.compile(r"^[0-9]{1,5}(\.[0-9]{1,5})?$")
_METRIC_NAME_PATTERN = re.compile(r"^[A-Za-z &]{1,50}$")
_NAME_SEARCH_PATTERN = re.compile(r"^[A-Za-z0-9 &./-]{1,50}$")

# How one period is labelled in a series; fixed SQL, chosen by key, never built from input.
PERIOD_EXPRESSIONS = {
    "day": "CONVERT(VARCHAR(10), m.date_ad, 23)",
    "week": "CONVERT(VARCHAR(10), DATEADD(week, DATEDIFF(week, 0, m.date_ad), 0), 23)",
    "month": "CONVERT(VARCHAR(7), m.date_ad, 23)",
    "bs_month": "CONCAT(d.year_bs, '-', RIGHT('0' + CAST(d.month_bs AS VARCHAR(2)), 2))",
}

# Ratios as numerator / denominator metrics x 100, the formulas of sp_RefreshDailyRatios. Computing
# them from summed metrics gives the correct value for several branches together (averaging the
# per-branch ratios would not).
RATIO_FORMULAS = {
    "loan_to_deposit": ("Total Loans", "Total Deposits"),
    "liquid_assets_to_deposit": ("Liquid Assets", "Total Deposits"),
    "borrowing_to_deposit": ("Total Borrowings", "Total Deposits"),
    "loan_to_assets": ("Total Loans", "Total Assets"),
    "investment_to_assets": ("Total Investments", "Total Assets"),
    "borrowing_to_assets": ("Total Borrowings", "Total Assets"),
    "expense_to_income": ("Total Expenses", "Total Income"),
    "cash_to_deposit": ("Cash & Bank", "Total Deposits"),
}
CHANGE_PERIODS = ("day", "month", "yoy", "fytd")
BS_MONTH_COUNT = 12
FISCAL_YEAR_PATTERN = re.compile(r"\d{4}/\d{2}")
MAX_TOP_N = 50
RECONCILIATION_TOLERANCE = 0.01


class CopomisDataService:
    """
    Repository layer for COPOMIS star schema views.
    Executes parameterized read-only queries against pre-built SQL Server views.
    """

    DEFAULT_LIMIT = 50
    MAX_LIMIT = 200

    def __init__(self, db: DatabaseService | None = None) -> None:
        self.db = db or DatabaseService()

    # --- Input Validation Helpers ---

    def _validate_branch_code(self, branch_code: str | list[str] | None) -> None:
        """Raise ValueError unless the branch code (or every code in a list) is alphanumeric."""
        if branch_code is not None:
            if isinstance(branch_code, list):
                for bc in branch_code:
                    if not _BRANCH_CODE_PATTERN.match(bc):
                        raise ValueError(f"Invalid branch_code format in list: '{bc}'.")
            elif not _BRANCH_CODE_PATTERN.match(branch_code):
                raise ValueError(f"Invalid branch_code format: '{branch_code}'.")

    def _validate_date(self, date_str: str | None) -> None:
        """Raise ValueError unless the date is YYYY-MM-DD."""
        if date_str is not None and not _DATE_PATTERN.match(date_str):
            raise ValueError(f"Invalid date format: '{date_str}'. Expected 'YYYY-MM-DD'.")

    def _validate_head_code(self, head_code: str | None) -> None:
        """Raise ValueError unless the head code matches the allowed pattern."""
        if head_code is not None and not _HEAD_CODE_PATTERN.match(head_code):
            raise ValueError(f"Invalid head_code format: '{head_code}'.")

    def _clamp_limit(self, limit: int) -> int:
        """Force the row limit into 1..MAX_LIMIT."""
        return max(1, min(limit, self.MAX_LIMIT))

    def _build_select_clause(self, columns: list[str] | None) -> str:
        """Return a safe column list; names failing the identifier check are dropped."""
        if not columns:
            return "*"
        clean_cols = [c for c in columns if re.match(r"^[A-Za-z0-9_]+$", c)]
        return ", ".join(clean_cols) if clean_cols else "*"

    def _apply_branch_filter(
        self,
        conditions: list[str],
        params: dict[str, Any],
        branch_code: str | list[str] | None,
        column: str = "branch_code",
    ) -> None:
        """Append a bound-parameter branch condition (= or IN) when a branch is given."""
        if branch_code:
            if isinstance(branch_code, list):
                placeholders = []
                for i, bc in enumerate(branch_code):
                    key = f"branch_code_{i}"
                    placeholders.append(f":{key}")
                    params[key] = bc
                conditions.append(f"{column} IN ({','.join(placeholders)})")
            else:
                conditions.append(f"{column} = :branch_code")
                params["branch_code"] = branch_code

    # --- Query Execution ---

    def _execute(
        self, query_str: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Run a parameterized read query and return rows as dicts; log and re-raise errors."""
        try:
            with self.db.engine.connect() as conn:
                result = conn.execute(text(query_str), params or {})
                if result.returns_rows:
                    return [dict(row._mapping) for row in result]
                return []
        except Exception as e:
            logger.error(
                "COPOMIS query execution failed",
                metadata={"error": str(e), "query": query_str},
            )
            raise

    # --- Metric Snapshot ---

    def get_metric_snapshot(
        self,
        metric_name: str | None = None,
        branch_code: str | list[str] | None = None,
        date_ad: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        columns: list[str] | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Retrieve pre-computed composite metrics with day/month/year changes.

        When branch_code is provided, returns per-branch data.
        When branch_code is None, aggregates (SUM) across all branches
        to return organization-wide totals.
        """
        self._validate_branch_code(branch_code)
        self._validate_date(date_ad)
        self._validate_date(from_date)
        self._validate_date(to_date)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if metric_name:
            conditions.append("metric_name = :metric_name")
            params["metric_name"] = metric_name
        if date_ad:
            conditions.append("date_ad = :date_ad")
            params["date_ad"] = date_ad
        if from_date:
            conditions.append("date_ad >= :from_date")
            params["from_date"] = from_date
        if to_date:
            conditions.append("date_ad <= :to_date")
            params["to_date"] = to_date

        self._apply_branch_filter(conditions, params, branch_code)

        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        select = self._build_select_clause(columns)
        query = f"SELECT TOP {limit} {select} FROM vw_MetricSnapshot{where} ORDER BY date_ad DESC, branch_code"

        logger.info("Fetching metric snapshot", metadata={"filters": params})
        return self._execute(query, params)

    # --- Balance of an account group ---

    def get_group_balance(
        self,
        group_code: str,
        date_ad: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Sum of ``bal_current`` over every sub-head of an account group, per branch, on one date.

        ``group_code`` is the group's number without a dot, e.g. ``90`` adds up 90.1, 90.2, ...
        (the group's own roll-up row ``90`` is not added, which would count the money twice).
        Without ``date_ad`` the latest date that has data is used.
        """
        if not _GROUP_CODE_PATTERN.match(group_code):
            raise ValueError(f"Invalid group_code format: '{group_code}'.")
        self._validate_date(date_ad)
        self._validate_branch_code(branch_code)

        params: dict[str, Any] = {"head_pattern": f"{group_code}.%"}
        conditions = ["head_code LIKE :head_pattern"]
        if date_ad:
            conditions.append("date_ad = :date_ad")
            params["date_ad"] = date_ad
        else:
            conditions.append("date_ad = (SELECT MAX(date_ad) FROM vw_BalanceTrend)")
        self._apply_branch_filter(conditions, params, branch_code)

        query = (
            "SELECT date_ad, branch_code, SUM(bal_current) AS balance FROM vw_BalanceTrend"
            f" WHERE {' AND '.join(conditions)} GROUP BY date_ad, branch_code ORDER BY branch_code"
        )
        logger.info("Fetching group balance", metadata={"group": group_code, "filters": params})
        return self._execute(query, params)

    # --- Balance Trend ---

    def get_balance_trend(
        self,
        head_code: str | None = None,
        financial_category: str | None = None,
        branch_code: str | list[str] | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        columns: list[str] | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Retrieve account head balances with rolling stats and trend indicators."""
        self._validate_head_code(head_code)
        self._validate_branch_code(branch_code)
        self._validate_date(from_date)
        self._validate_date(to_date)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if head_code:
            if "%" in head_code:
                conditions.append("head_code LIKE :head_code")
            else:
                conditions.append("head_code = :head_code")
            params["head_code"] = head_code
        if financial_category:
            conditions.append("financial_category = :financial_category")
            params["financial_category"] = financial_category
        self._apply_branch_filter(conditions, params, branch_code)
        if from_date:
            conditions.append("date_ad >= :from_date")
            params["from_date"] = from_date
        if to_date:
            conditions.append("date_ad <= :to_date")
            params["to_date"] = to_date

        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        select = self._build_select_clause(columns)
        query = f"SELECT TOP {limit} {select} FROM vw_BalanceTrend{where} ORDER BY date_ad DESC, head_code"

        logger.info("Fetching balance trend", metadata={"filters": params})
        return self._execute(query, params)

    # --- Ratio Snapshot ---

    def get_ratio_snapshot(
        self,
        branch_code: str | list[str] | None = None,
        date_ad: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Retrieve pre-computed financial ratios."""
        self._validate_branch_code(branch_code)
        self._validate_date(date_ad)
        self._validate_date(from_date)
        self._validate_date(to_date)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        self._apply_branch_filter(conditions, params, branch_code)
        if date_ad:
            conditions.append("date_ad = :date_ad")
            params["date_ad"] = date_ad
        if from_date:
            conditions.append("date_ad >= :from_date")
            params["from_date"] = from_date
        if to_date:
            conditions.append("date_ad <= :to_date")
            params["to_date"] = to_date

        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"SELECT TOP {limit} * FROM vw_RatioSnapshot{where} ORDER BY date_ad DESC"

        logger.info("Fetching ratio snapshot", metadata={"filters": params})
        return self._execute(query, params)

    # --- Anomalies ---

    def get_anomalies(
        self,
        date_ad: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        financial_category: str | None = None,
        branch_code: str | list[str] | None = None,
        min_zscore: float = 2.0,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Retrieve account heads with statistical anomalies."""
        self._validate_date(date_ad)
        self._validate_date(from_date)
        self._validate_date(to_date)
        self._validate_branch_code(branch_code)
        limit = self._clamp_limit(limit)

        # Make the query sargable (index-friendly) by avoiding ABS()
        conditions: list[str] = ["(zscore_30d >= :min_zscore OR zscore_30d <= :neg_min_zscore)"]
        params: dict[str, Any] = {"min_zscore": min_zscore, "neg_min_zscore": -min_zscore}

        if date_ad:
            conditions.append("date_ad = :date_ad")
            params["date_ad"] = date_ad
        if from_date:
            conditions.append("date_ad >= :from_date")
            params["from_date"] = from_date
        if to_date:
            conditions.append("date_ad <= :to_date")
            params["to_date"] = to_date
        if financial_category:
            conditions.append("financial_category = :financial_category")
            params["financial_category"] = financial_category
        self._apply_branch_filter(conditions, params, branch_code)

        where = " WHERE " + " AND ".join(conditions)
        query = f"SELECT TOP {limit} * FROM vw_Anomalies{where} ORDER BY ABS(zscore_30d) DESC"

        logger.info("Fetching anomalies", metadata={"filters": params})
        return self._execute(query, params)

    # --- CAGR ---

    def get_cagr(
        self,
        metric_name: str | None = None,
        branch_code: str | list[str] | None = None,
        period_years: int | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Retrieve compound annual growth rates."""
        self._validate_branch_code(branch_code)
        limit = self._clamp_limit(limit)

        conditions: list[str] = ["cagr_pct IS NOT NULL"]  # longer periods are empty without history
        params: dict[str, Any] = {}

        if metric_name:
            conditions.append("metric_name = :metric_name")
            params["metric_name"] = metric_name
        self._apply_branch_filter(conditions, params, branch_code)
        if period_years is not None:
            conditions.append("period_years = :period_years")
            params["period_years"] = period_years

        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"SELECT TOP {limit} * FROM vw_CAGR{where} ORDER BY date_ad DESC, metric_name"

        logger.info("Fetching CAGR", metadata={"filters": params})
        return self._execute(query, params)

    # --- Account Head Info ---

    def get_account_head_info(
        self,
        head_code: str | None = None,
        financial_category: str | None = None,
        financial_subcategory: str | None = None,
        is_leaf: bool | None = None,
        limit: int = DEFAULT_LIMIT,
        name_contains: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve account head metadata, descriptions, and hierarchy."""
        self._validate_head_code(head_code)
        if name_contains is not None and not _NAME_SEARCH_PATTERN.match(name_contains):
            raise ValueError(f"Invalid name search: '{name_contains}'.")
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if head_code:
            conditions.append("head_code = :head_code")
            params["head_code"] = head_code
        if financial_category:
            conditions.append("financial_category = :financial_category")
            params["financial_category"] = financial_category
        if financial_subcategory:
            conditions.append("financial_subcategory = :financial_subcategory")
            params["financial_subcategory"] = financial_subcategory
        if is_leaf is not None:
            conditions.append("is_leaf = :is_leaf")
            params["is_leaf"] = 1 if is_leaf else 0
        if name_contains:
            conditions.append("head_name_clean LIKE :name_pattern")
            params["name_pattern"] = f"%{name_contains}%"

        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"SELECT TOP {limit} * FROM DIM_ACCOUNT_HEAD{where} ORDER BY cs_sort_key"

        logger.info("Fetching account head info", metadata={"filters": params})
        return self._execute(query, params)

    # --- Summaries computed in the database ---

    def _date_condition(self, column: str, date_ad: str | None, view: str, params: dict) -> str:
        """``column = :date_ad`` or, without a date, the latest date that has data in ``view``."""
        self._validate_date(date_ad)
        if date_ad:
            params["date_ad"] = date_ad
            return f"{column} = :date_ad"
        return f"{column} = (SELECT MAX(date_ad) FROM {view})"

    def _range_conditions(
        self, column: str, from_date: str | None, to_date: str | None, params: dict
    ) -> list[str]:
        """Bound ``>=`` / ``<=`` conditions for an optional date range."""
        self._validate_date(from_date)
        self._validate_date(to_date)
        conditions = []
        if from_date:
            conditions.append(f"{column} >= :from_date")
            params["from_date"] = from_date
        if to_date:
            conditions.append(f"{column} <= :to_date")
            params["to_date"] = to_date
        return conditions

    @staticmethod
    def _validate_metric_names(names: list[str]) -> None:
        """Raise ValueError unless every metric name is plain text."""
        if not names or any(not _METRIC_NAME_PATTERN.match(n) for n in names):
            raise ValueError("Invalid or missing metric name.")

    def get_metric_totals(
        self,
        metric_names: list[str],
        date_ad: str | None = None,
        branch_code: str | list[str] | None = None,
        by_branch: bool = False,
    ) -> list[dict[str, Any]]:
        """Metric values and absolute changes summed over the branches, on one date.

        Without ``date_ad`` the latest date is used. ``by_branch`` adds one row per branch.
        """
        self._validate_metric_names(metric_names)
        self._validate_branch_code(branch_code)
        params: dict[str, Any] = {}
        placeholders = []
        for i, name in enumerate(metric_names):
            params[f"metric_{i}"] = name
            placeholders.append(f":metric_{i}")
        conditions = [
            f"metric_name IN ({','.join(placeholders)})",
            self._date_condition("date_ad", date_ad, "vw_MetricSnapshot", params),
        ]
        self._apply_branch_filter(conditions, params, branch_code)
        group = "date_ad, metric_name" + (", branch_code" if by_branch else "")
        changes = ", ".join(f"SUM(chg_{p}_abs) AS chg_{p}_abs" for p in CHANGE_PERIODS)
        query = (
            f"SELECT {group}, SUM(metric_value) AS value, {changes} FROM vw_MetricSnapshot"
            f" WHERE {' AND '.join(conditions)} GROUP BY {group} ORDER BY {group}"
        )
        logger.info("Fetching metric totals", metadata={"filters": params})
        return self._execute(query, params)

    def get_metric_series(
        self,
        metric_name: str,
        granularity: str = "month",
        from_date: str | None = None,
        to_date: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """One value per period (the last day of each period), summed over the branches."""
        self._validate_metric_names([metric_name])
        self._validate_branch_code(branch_code)
        if granularity not in PERIOD_EXPRESSIONS:
            raise ValueError(f"granularity must be one of {sorted(PERIOD_EXPRESSIONS)}.")
        period = PERIOD_EXPRESSIONS[granularity]
        params: dict[str, Any] = {"metric_name": metric_name}
        conditions = ["m.metric_name = :metric_name"]
        conditions += self._range_conditions("m.date_ad", from_date, to_date, params)
        self._apply_branch_filter(conditions, params, branch_code, column="m.branch_code")
        query = (
            f"WITH daily AS (SELECT m.date_ad, {period} AS period, SUM(m.metric_value) AS value"
            " FROM vw_MetricSnapshot m JOIN DIM_DATE d ON d.date_ad = m.date_ad"
            f" WHERE {' AND '.join(conditions)} GROUP BY m.date_ad, {period}),"
            " ranked AS (SELECT period, date_ad, value,"
            " ROW_NUMBER() OVER (PARTITION BY period ORDER BY date_ad DESC) AS rn FROM daily)"
            " SELECT period, date_ad AS period_end, value FROM ranked WHERE rn = 1"
            " ORDER BY period_end"
        )
        logger.info(
            "Fetching metric series", metadata={"granularity": granularity, "filters": params}
        )
        return self._execute(query, params)

    def get_largest_daily_changes(
        self,
        metric_name: str,
        top_n: int = 5,
        direction: str = "both",
        from_date: str | None = None,
        to_date: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """The biggest day-over-day changes of a metric summed over the branches."""
        self._validate_metric_names([metric_name])
        self._validate_branch_code(branch_code)
        order = {"both": "ABS(change) DESC", "up": "change DESC", "down": "change ASC"}
        if direction not in order:
            raise ValueError("direction must be 'both', 'up' or 'down'.")
        top_n = max(1, min(top_n, MAX_TOP_N))
        params: dict[str, Any] = {"metric_name": metric_name}
        conditions = ["metric_name = :metric_name"]
        conditions += self._range_conditions("date_ad", from_date, to_date, params)
        self._apply_branch_filter(conditions, params, branch_code)
        query = (
            "WITH daily AS (SELECT date_ad, SUM(metric_value) AS value FROM vw_MetricSnapshot"
            f" WHERE {' AND '.join(conditions)} GROUP BY date_ad),"
            " changes AS (SELECT date_ad, value, value - LAG(value) OVER (ORDER BY date_ad) AS change"
            " FROM daily)"
            f" SELECT TOP {top_n} date_ad, value, change FROM changes WHERE change IS NOT NULL"
            f" ORDER BY {order[direction]}"
        )
        logger.info("Fetching largest changes", metadata={"filters": params})
        return self._execute(query, params)

    def get_head_breakdown(
        self,
        group_code: str,
        date_ad: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Balance of every leaf head under a group, summed over the branches, largest first.

        Only leaf heads are returned, so no amount is counted twice.
        """
        if not _GROUP_CODE_PATTERN.match(group_code):
            raise ValueError(f"Invalid group_code format: '{group_code}'.")
        self._validate_branch_code(branch_code)
        params: dict[str, Any] = {"head_pattern": f"{group_code}.%"}
        conditions = [
            "ah.is_leaf = 1",
            "bt.head_code LIKE :head_pattern",
            self._date_condition("bt.date_ad", date_ad, "vw_BalanceTrend", params),
        ]
        self._apply_branch_filter(conditions, params, branch_code, column="bt.branch_code")
        query = (
            "SELECT bt.date_ad, bt.head_code, bt.head_name_clean, SUM(bt.bal_current) AS balance"
            " FROM vw_BalanceTrend bt JOIN DIM_ACCOUNT_HEAD ah ON ah.head_code = bt.head_code"
            f" WHERE {' AND '.join(conditions)}"
            " GROUP BY bt.date_ad, bt.head_code, bt.head_name_clean ORDER BY balance DESC"
        )
        logger.info("Fetching head breakdown", metadata={"group": group_code, "filters": params})
        return self._execute(query, params)

    def get_account_balances(
        self,
        name_contains: str | None = None,
        head_code: str | None = None,
        date_ad: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Balance of the account heads matching a name or code, summed over the branches."""
        if not name_contains and not head_code:
            raise ValueError("Give name_contains or head_code.")
        if name_contains is not None and not _NAME_SEARCH_PATTERN.match(name_contains):
            raise ValueError(f"Invalid name search: '{name_contains}'.")
        self._validate_head_code(head_code)
        self._validate_branch_code(branch_code)
        params: dict[str, Any] = {}
        conditions = [self._date_condition("bt.date_ad", date_ad, "vw_BalanceTrend", params)]
        if name_contains:
            conditions.append("bt.head_name_clean LIKE :name_pattern")
            params["name_pattern"] = f"%{name_contains}%"
        if head_code:
            conditions.append("bt.head_code = :head_code")
            params["head_code"] = head_code
        self._apply_branch_filter(conditions, params, branch_code, column="bt.branch_code")
        query = (
            f"SELECT TOP {MAX_TOP_N} bt.date_ad, bt.head_code, bt.head_name_clean, ah.is_leaf,"
            " ah.financial_subcategory, SUM(bt.bal_current) AS balance"
            " FROM vw_BalanceTrend bt JOIN DIM_ACCOUNT_HEAD ah ON ah.head_code = bt.head_code"
            f" WHERE {' AND '.join(conditions)}"
            " GROUP BY bt.date_ad, bt.head_code, bt.head_name_clean, ah.is_leaf,"
            " ah.financial_subcategory, ah.cs_sort_key ORDER BY ah.cs_sort_key"
        )
        logger.info("Fetching account balances", metadata={"filters": params})
        return self._execute(query, params)

    def get_anomaly_summary(
        self,
        anomaly_type: str = "STATISTICAL_OUTLIER",
        top_n: int = 10,
        date_ad: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> dict[str, Any]:
        """Counts per anomaly type and the strongest anomalies of one type, leaf heads only."""
        if anomaly_type not in ("STATISTICAL_OUTLIER", "12M_HIGH", "12M_LOW"):
            raise ValueError("anomaly_type must be STATISTICAL_OUTLIER, 12M_HIGH or 12M_LOW.")
        self._validate_branch_code(branch_code)
        top_n = max(1, min(top_n, MAX_TOP_N))
        params: dict[str, Any] = {}
        conditions = [
            "ah.is_leaf = 1",
            self._date_condition("a.date_ad", date_ad, "vw_Anomalies", params),
        ]
        self._apply_branch_filter(conditions, params, branch_code, column="a.branch_code")
        source = (
            " FROM vw_Anomalies a JOIN DIM_ACCOUNT_HEAD ah ON ah.head_code = a.head_code"
            f" WHERE {' AND '.join(conditions)}"
        )
        counts = self._execute(
            f"SELECT a.anomaly_type, COUNT(*) AS count{source} GROUP BY a.anomaly_type", params
        )
        top = self._execute(
            f"SELECT TOP {top_n} a.date_ad, a.branch_code, a.head_code, a.head_name_clean,"
            f" a.bal_current, a.avg_30d, a.zscore_30d{source} AND a.anomaly_type = :anomaly_type"
            " ORDER BY ABS(a.zscore_30d) DESC",
            {**params, "anomaly_type": anomaly_type},
        )
        logger.info("Fetching anomaly summary", metadata={"filters": params})
        return {"counts": counts, "top": top}

    def check_reconciliation(
        self,
        date_ad: str | None = None,
        group_code: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Every group head against the sum of its direct sub-heads, per branch, on one date."""
        if group_code is not None and not _GROUP_CODE_PATTERN.match(group_code):
            raise ValueError(f"Invalid group_code format: '{group_code}'.")
        self._validate_branch_code(branch_code)
        params: dict[str, Any] = {}
        conditions = [
            "p.is_leaf = 0",
            self._date_condition("pb.date_ad", date_ad, "vw_BalanceTrend", params),
        ]
        if group_code:
            conditions.append("p.head_code = :group_code")
            params["group_code"] = group_code
        self._apply_branch_filter(conditions, params, branch_code, column="pb.branch_code")
        query = (
            "SELECT pb.date_ad, pb.branch_code, p.head_code, p.head_name_clean,"
            " pb.bal_current AS group_balance, SUM(cb.bal_current) AS sub_heads_total"
            " FROM DIM_ACCOUNT_HEAD p JOIN DIM_ACCOUNT_HEAD c ON c.parent_id = p.account_head_id"
            " JOIN vw_BalanceTrend pb ON pb.head_code = p.head_code"
            " JOIN vw_BalanceTrend cb ON cb.head_code = c.head_code"
            " AND cb.branch_code = pb.branch_code AND cb.date_ad = pb.date_ad"
            f" WHERE {' AND '.join(conditions)}"
            " GROUP BY pb.date_ad, pb.branch_code, p.head_code, p.head_name_clean, pb.bal_current"
            " ORDER BY p.head_code, pb.branch_code"
        )
        logger.info("Checking reconciliation", metadata={"filters": params})
        return self._execute(query, params)

    def check_data_coverage(
        self,
        from_date: str | None = None,
        to_date: str | None = None,
        branch_code: str | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Calendar days in the range (default: the whole data range) with no data for a branch."""
        self._validate_branch_code(branch_code)
        params: dict[str, Any] = {}
        conditions = [
            "d.date_ad >= COALESCE(:from_date, (SELECT MIN(date_ad) FROM vw_MetricSnapshot))",
            "d.date_ad <= COALESCE(:to_date, (SELECT MAX(date_ad) FROM vw_MetricSnapshot))",
        ]
        self._validate_date(from_date)
        self._validate_date(to_date)
        params["from_date"] = from_date
        params["to_date"] = to_date
        branch_conditions: list[str] = []
        self._apply_branch_filter(branch_conditions, params, branch_code)
        branch_where = (" WHERE " + " AND ".join(branch_conditions)) if branch_conditions else ""
        query = (
            "SELECT d.date_ad, d.date_bs, d.day_name, d.is_public_holiday, b.branch_code"
            f" FROM DIM_DATE d CROSS JOIN (SELECT DISTINCT branch_code FROM vw_MetricSnapshot{branch_where}) b"
            f" WHERE {' AND '.join(conditions)}"
            " AND NOT EXISTS (SELECT 1 FROM vw_MetricSnapshot m"
            " WHERE m.date_ad = d.date_ad AND m.branch_code = b.branch_code)"
            " ORDER BY d.date_ad, b.branch_code"
        )
        logger.info("Checking data coverage", metadata={"filters": params})
        return self._execute(query, params)

    # --- Date Info ---

    def get_date_info(
        self,
        date_ad: str | None = None,
        date_bs: str | None = None,
        year_bs: int | None = None,
        fiscal_year_bs: str | None = None,
        month_bs: int | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Retrieve date info for BS/AD conversion and fiscal year lookup.

        A month is chosen by its number (1 = Baisakh ... 12 = Chaitra), never by its stored name.
        ``year_bs`` is the BS calendar year; ``fiscal_year_bs`` must look like ``2081/82``.
        """
        if month_bs is not None and not 1 <= month_bs <= BS_MONTH_COUNT:
            raise ValueError(f"month_bs must be 1 to {BS_MONTH_COUNT}.")
        if fiscal_year_bs and not FISCAL_YEAR_PATTERN.fullmatch(fiscal_year_bs):
            raise ValueError(
                "fiscal_year_bs must look like '2081/82'; for a BS calendar year use year_bs."
            )
        self._validate_date(date_ad)
        self._validate_date(date_bs)
        limit = self._clamp_limit(limit)

        conditions: list[str] = []
        params: dict[str, Any] = {}

        if date_ad:
            conditions.append("date_ad = :date_ad")
            params["date_ad"] = date_ad
        if date_bs:
            conditions.append("date_bs = :date_bs")
            params["date_bs"] = date_bs
        if year_bs is not None:
            conditions.append("year_bs = :year_bs")
            params["year_bs"] = year_bs
        if fiscal_year_bs:
            conditions.append("fiscal_year_bs = :fiscal_year_bs")
            params["fiscal_year_bs"] = fiscal_year_bs
        if month_bs is not None:
            conditions.append("month_bs = :month_bs")
            params["month_bs"] = month_bs

        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"SELECT TOP {limit} * FROM DIM_DATE{where} ORDER BY date_ad DESC"

        logger.info("Fetching date info", metadata={"filters": params})
        return self._execute(query, params)


# --- Global Cache State ---
_DATE_RANGE_CACHE: tuple[str, str] | None = None
_DATE_RANGE_TIMESTAMP = 0.0


def _load_date_range() -> tuple[str, str] | None:
    """The first and last ``date_ad`` that have data, or None when the database is unavailable.

    Uses a time-to-live (TTL) cache so long-running servers detect new daily data.
    """
    global _DATE_RANGE_CACHE, _DATE_RANGE_TIMESTAMP

    now = time.time()
    ttl = get_settings().CACHE_TTL_SECONDS
    if _DATE_RANGE_CACHE and (now - _DATE_RANGE_TIMESTAMP < ttl):
        return _DATE_RANGE_CACHE

    try:
        service = CopomisDataService()
        res = service._execute(
            "SELECT MIN(date_ad) as min_date, MAX(date_ad) as max_date FROM vw_MetricSnapshot"
        )
        if res and res[0].get("min_date") and res[0].get("max_date"):
            _DATE_RANGE_CACHE = (str(res[0]["min_date"]), str(res[0]["max_date"]))
            _DATE_RANGE_TIMESTAMP = now
            return _DATE_RANGE_CACHE
    except Exception:
        pass
    return None  # not cached, so the next call retries


def get_dynamic_anchor_date() -> str:
    """
    Dynamically fetches the latest available date from the database.
    Falls back to system's current date if the DB is unavailable.
    """
    date_range = _load_date_range()
    return date_range[1] if date_range else datetime.now().strftime("%Y-%m-%d")


def get_data_range_note() -> str:
    """A prompt sentence naming the dates that have data, or an empty string if unknown."""
    date_range = _load_date_range()
    if not date_range:
        return ""
    start, end = date_range
    return (
        f"\nData exists only from {start} to {end} (AD). Never query dates outside this range; "
        "if the user asks for one, say that no data exists for it."
    )
