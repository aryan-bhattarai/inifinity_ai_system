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
_GROUP_CODE_PATTERN = re.compile(r"^[0-9]{1,5}$")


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
        self, conditions: list[str], params: dict[str, Any], branch_code: str | list[str] | None
    ) -> None:
        """Append a bound-parameter branch condition (= or IN) when a branch is given."""
        if branch_code:
            if isinstance(branch_code, list):
                placeholders = []
                for i, bc in enumerate(branch_code):
                    key = f"branch_code_{i}"
                    placeholders.append(f":{key}")
                    params[key] = bc
                conditions.append(f"branch_code IN ({','.join(placeholders)})")
            else:
                conditions.append("branch_code = :branch_code")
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

        conditions: list[str] = []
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
    ) -> list[dict[str, Any]]:
        """Retrieve account head metadata, descriptions, and hierarchy."""
        self._validate_head_code(head_code)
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

        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"SELECT TOP {limit} * FROM DIM_ACCOUNT_HEAD{where} ORDER BY cs_sort_key"

        logger.info("Fetching account head info", metadata={"filters": params})
        return self._execute(query, params)

    # --- Date Info ---

    def get_date_info(
        self,
        date_ad: str | None = None,
        date_bs: str | None = None,
        fiscal_year_bs: str | None = None,
        month_name_bs: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[dict[str, Any]]:
        """Retrieve date info for BS/AD conversion and fiscal year lookup."""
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
        if fiscal_year_bs:
            conditions.append("fiscal_year_bs = :fiscal_year_bs")
            params["fiscal_year_bs"] = fiscal_year_bs
        if month_name_bs:
            conditions.append("month_name_bs = :month_name_bs")
            params["month_name_bs"] = month_name_bs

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
