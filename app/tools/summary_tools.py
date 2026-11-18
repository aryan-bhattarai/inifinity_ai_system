"""Agent tools that return finished answers computed in the database: totals, series, rankings.

Layer: agent tools. Each tool asks ``CopomisDataService`` for a result the database has already
summed, ranked or compared, and returns a small JSON object, so the model only explains numbers
and never adds up rows itself. Totals are over the branches the user may see: the branch filter
comes from the verified user context (``copomis_tools._scoped_service``), exactly as for the other
tools. Numbers are rounded (amounts to 2 decimals, percentages to 2) to keep the output small.

Depends on:
    - ``app.services.copomis_data_service``: the summary queries and ``RATIO_FORMULAS``.
    - ``app.tools.copomis_tools``: branch-scoped data service for the calling user.
    - ``langchain_core``: ``tool`` and ``RunnableConfig``.

Used by:
    - ``app.tools``: ``summary_tools`` joins ``all_tools`` for ``tool_execution_node``.
    - The executor nodes bind the tools that fit their field.
    - ``tests.test_summary_tools``.

Notes:
    - Errors are returned as ``{"error": ...}`` text for the model, like the other tools.
"""

import json
from decimal import Decimal
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.metric_definitions import get_metric_catalog
from app.metric_definitions.models import FLOW_KIND
from app.models.nepali_calendar import BS_MONTHS
from app.services.copomis_data_service import CHANGE_PERIODS, RATIO_FORMULAS, get_data_range_note
from app.tools.copomis_tools import _scoped_service

# A month in a Nepali bank is a Nepali month: series use it unless an English month is asked for.
BS_MONTH = "bs_month"
DEFAULT_GRANULARITY = BS_MONTH
_METRIC_CATALOG = get_metric_catalog()
FLOW_ROW_NOTE = (
    "running total since Shrawan 1 (the fiscal year start, when it was zero): "
    "fiscal_year_to_date is the year so far; bs_month_to_date is what came in during the BS "
    "month up to this date (on a month's last day: the whole month); this_day is this day's"
)
FLOW_SERIES_NOTE = (
    "Each value is a running total since Shrawan 1 (the fiscal year to date), not that period's "
    "amount. A period's own amount is its change from the period before; for the first period "
    "of a fiscal year it is the value itself."
)
AMOUNT_PLACES = 2
PERCENT_PLACES = 2
DEFAULT_TOP_N = 10
MAX_LISTED_ITEMS = 30
NO_DATA = (
    "ERROR_NO_DATA_FOUND: The database returned no records for this date/filter. "
    "You MUST explicitly tell the user that the data is missing or unavailable."
)
UNAVAILABLE_RATIOS = ("staff_expense_ratio", "interest_income_ratio")
NO_ACCOUNT_MATCH = (
    "NO_MATCH: no account head has that name. If the user meant a metric (deposits, loans, "
    "income, expenses, assets, ...), call get_metric_totals instead."
)
ACCOUNT_TOTAL_NOTE = (
    "total is the sum of the matched heads without double counting; heads with part_of are "
    "already inside that group's balance. Never add them to the group."
)


def _num(value: Any, places: int = AMOUNT_PLACES) -> float | None:
    """A rounded float, or None."""
    return None if value is None else round(float(value), places)


def _pct(part: Any, whole: Any) -> float | None:
    """``part / whole * 100`` rounded, or None when it cannot be computed."""
    if part is None or whole in (None, 0) or Decimal(str(whole)) == 0:
        return None
    return round(float(part) / float(whole) * 100, PERCENT_PLACES)


def _change_pct(change: Any, previous: Any) -> float | None:
    """A change as a % of the size of the earlier value, so the sign is the direction.

    Dividing by a negative earlier value would flip it: a loss growing from -1M to -40M would
    read +3900%. Against its size it reads -3900% (worse).
    """
    return _pct(change, None if previous is None else abs(previous))


def _compact(row: dict[str, Any]) -> dict[str, Any]:
    """Drops empty values so the model does not read nulls."""
    return {key: value for key, value in row.items() if value is not None}


def _reply(payload: Any) -> str:
    """Compact JSON for the model."""
    return json.dumps(payload, default=str, separators=(",", ":"))


def _run(action) -> str:
    """Runs a tool body and turns access and input errors into model-readable text."""
    try:
        return action()
    except PermissionError as exc:
        return _reply({"error": f"ACCESS_DENIED: {exc!s}"})
    except ValueError as exc:
        return _reply({"error": f"INVALID_INPUT: {exc!s}"})
    except Exception as exc:
        return _reply({"error": f"Query failed: {exc!s}"})


def _is_flow(metric_name: str) -> bool:
    """Whether ``config/metrics.yaml`` defines the metric as a running total of the fiscal year."""
    metric = _METRIC_CATALOG.find(metric_name)
    return metric is not None and metric.kind == FLOW_KIND


def _flow_row(row: dict[str, Any]) -> dict[str, Any]:
    """A running total, named for what it is so it is never read as a month's or a balance.

    ``fiscal_year_to_date`` is the value (since Shrawan 1); ``bs_month_to_date`` and
    ``this_day`` are what was earned or spent in the BS month up to this date and on this day.
    Percent changes of a running total against its own earlier total mean nothing and are left
    out; the year-on-year change compares like with like and is kept.
    """
    change_yoy = row.get("chg_yoy_abs")
    previous_year = None if change_yoy is None else row["value"] - change_yoy
    return _compact(
        {
            "metric": row["metric_name"],
            "branch_code": row.get("branch_code"),
            "kind": FLOW_ROW_NOTE,
            "fiscal_year_to_date": _num(row["value"]),
            "bs_month_to_date": _num(row.get("chg_month_abs")),
            "this_day": _num(row.get("chg_day_abs")),
            "change_yoy": _num(change_yoy),
            "change_yoy_pct": _change_pct(change_yoy, previous_year),
        }
    )


def _metric_row(row: dict[str, Any]) -> dict[str, Any]:
    """Value plus absolute and percentage change for each period (percentages from the sums)."""
    if _is_flow(row["metric_name"]):
        return _flow_row(row)
    value = row["value"]
    out: dict[str, Any] = {"metric": row["metric_name"], "value": _num(value)}
    if "branch_code" in row:
        out["branch_code"] = row["branch_code"]
    for period in CHANGE_PERIODS:
        change = row.get(f"chg_{period}_abs")
        out[f"change_{period}"] = _num(change)
        previous = None if change is None or value is None else value - change
        out[f"change_{period}_pct"] = _change_pct(change, previous)
    return _compact(out)


def _no_data() -> str:
    """The no-data reply, with the dates that do have data so the model need not guess one."""
    return NO_DATA + get_data_range_note().replace("\n", " ")


def _bs_month_label(period: str) -> str | None:
    """'2081-04' -> 'Shrawan 2081', so the model never has to name a month from its number."""
    year, _, month = period.partition("-")
    names = BS_MONTHS.get(int(month)) if month.isdigit() else None
    return f"{names[0].capitalize()} {year}" if names else None


def _with_changes(
    points: list[dict[str, Any]], granularity: str | None = None
) -> list[dict[str, Any]]:
    """Adds the change from the previous point to each point of a series (and BS month names)."""
    out, previous = [], None
    for point in points:
        value = point["value"]
        change = None if previous is None or value is None else value - previous
        label = _bs_month_label(str(point["period"])) if granularity == BS_MONTH else None
        out.append(
            _compact(
                {
                    "period": point["period"],
                    "month": label,
                    "period_end": point["period_end"],
                    "value": _num(value),
                    "change": _num(change),
                    "change_pct": _change_pct(change, previous),
                }
            )
        )
        previous = value
    return out


def _series_summary(points: list[dict[str, Any]]) -> dict[str, Any]:
    """First, last, overall change, highest and lowest of a series."""
    values = [p["value"] for p in points if p["value"] is not None]
    first, last = points[0]["value"], points[-1]["value"]
    change = None if first is None or last is None else last - first
    return _compact(
        {
            "first": _num(first),
            "last": _num(last),
            "total_change": _num(change),
            "total_change_pct": _change_pct(change, first),
            "highest": _num(max(values)) if values else None,
            "lowest": _num(min(values)) if values else None,
        }
    )


# --- Input schemas ---


class MetricTotalsInput(BaseModel):
    """Input schema for metric totals."""

    metric_names: list[str] = Field(
        description="One or more exact metric names, e.g. ['Total Deposits', 'Total Loans']."
    )
    date: str | None = Field(
        default=None,
        description="YYYY-MM-DD. Omit for the latest date. For 'compared to last day/month/year' omit it and read the change_* fields.",
    )
    branch_code: str | None = Field(
        default=None,
        description="Only when the user asks about ONE branch, e.g. '001'. To compare branches use by_branch instead.",
    )
    by_branch: bool = Field(
        default=False, description="Give each branch separately (use it to compare branches)."
    )


class SeriesInput(BaseModel):
    """Input schema for a time series."""

    granularity: str = Field(
        default=DEFAULT_GRANULARITY,
        description="'bs_month' (Nepali month, the default; each point names its month), 'month' (English month, only when the user names one), 'week' or 'day'. Use 'day' only for ranges up to 30 days.",
    )
    from_date: str | None = Field(
        default=None, description="YYYY-MM-DD. Omit for the start of the data."
    )
    to_date: str | None = Field(default=None, description="YYYY-MM-DD. Omit for the latest date.")
    branch_code: str | None = Field(default=None, description="One branch, e.g. '001'.")


class MetricSeriesInput(SeriesInput):
    """Input schema for a metric series."""

    metric_name: str = Field(description="Exact metric name, e.g. 'Total Deposits'.")


class RatioSeriesInput(SeriesInput):
    """Input schema for a ratio series."""

    ratio_name: str = Field(description="Ratio name, e.g. 'loan_to_deposit' (the CD ratio).")


class LargestChangesInput(BaseModel):
    """Input schema for the largest daily changes."""

    metric_name: str = Field(description="Exact metric name, e.g. 'Total Deposits'.")
    top_n: int = Field(default=5, description="How many days to return (max 50).")
    direction: str = Field(default="both", description="'both', 'up' (rises) or 'down' (falls).")
    from_date: str | None = Field(default=None, description="YYYY-MM-DD.")
    to_date: str | None = Field(default=None, description="YYYY-MM-DD.")
    branch_code: str | None = Field(default=None, description="One branch, e.g. '001'.")


class BreakdownInput(BaseModel):
    """Input schema for a breakdown of an account group."""

    group_code: str = Field(
        description="Account group number, e.g. '30' deposits, '110' loans, '150' expenses, '160' income, '90' bank balance, '150.17' operating expenses."
    )
    date: str | None = Field(default=None, description="YYYY-MM-DD. Omit for the latest date.")
    top_n: int = Field(default=DEFAULT_TOP_N, description="How many heads to list (max 50).")
    branch_code: str | None = Field(default=None, description="One branch, e.g. '001'.")


class AccountBalanceInput(BaseModel):
    """Input schema for the balance of specific account heads."""

    name_contains: str | None = Field(
        default=None, description="Part of the account name, e.g. 'child saving' or 'house rent'."
    )
    head_code: str | None = Field(default=None, description="Exact head code, e.g. '30.4'.")
    date: str | None = Field(default=None, description="YYYY-MM-DD. Omit for the latest date.")
    branch_code: str | None = Field(
        default=None, description="Only when the user asks about ONE branch, e.g. '001'."
    )


class RatiosInput(BaseModel):
    """Input schema for ratios."""

    ratio_names: list[str] | None = Field(
        default=None, description="Ratio names, e.g. ['loan_to_deposit']. Omit for all ratios."
    )
    date: str | None = Field(default=None, description="YYYY-MM-DD. Omit for the latest date.")
    branch_code: str | None = Field(default=None, description="One branch, e.g. '001'.")
    by_branch: bool = Field(default=False, description="Also give the ratio of each branch.")


class AnomalySummaryInput(BaseModel):
    """Input schema for the anomaly summary."""

    anomaly_type: str = Field(
        default="STATISTICAL_OUTLIER",
        description="'STATISTICAL_OUTLIER' (z-score beyond +-2), '12M_HIGH' or '12M_LOW'.",
    )
    top_n: int = Field(default=DEFAULT_TOP_N, description="How many anomalies to list (max 50).")
    date: str | None = Field(default=None, description="YYYY-MM-DD. Omit for the latest date.")
    branch_code: str | None = Field(default=None, description="One branch, e.g. '001'.")


class ReconciliationInput(BaseModel):
    """Input schema for the reconciliation check."""

    date: str | None = Field(default=None, description="YYYY-MM-DD. Omit for the latest date.")
    group_code: str | None = Field(default=None, description="One group, e.g. '30'. Omit for all.")
    branch_code: str | None = Field(default=None, description="One branch, e.g. '001'.")


class CoverageInput(BaseModel):
    """Input schema for the data coverage check."""

    from_date: str | None = Field(
        default=None, description="YYYY-MM-DD. Omit for the start of the data."
    )
    to_date: str | None = Field(default=None, description="YYYY-MM-DD. Omit for the latest date.")
    branch_code: str | None = Field(default=None, description="One branch, e.g. '001'.")


# --- Tools ---


@tool("get_metric_totals", args_schema=MetricTotalsInput)
def get_metric_totals(
    metric_names: list[str],
    date: str | None = None,
    branch_code: str | None = None,
    by_branch: bool = False,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    The value of one or more metrics on one date, TOTALLED over the branches you may see, with the
    change over a day, a month, a year (yoy) and the fiscal year to date (fytd), absolute and %.
    Use this for any "what is X" or "how much X" question about the metrics. Ask for several metrics
    in ONE call. by_branch=true also gives each branch.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        rows = service.get_metric_totals(metric_names, date, branches, by_branch)
        if not rows:
            return _no_data()
        found = {row["metric_name"] for row in rows}
        payload: dict[str, Any] = {
            "date_ad": rows[0]["date_ad"],
            "rows": [_metric_row(row) for row in rows],
        }
        missing = [name for name in metric_names if name not in found]
        if missing:
            payload["not_found"] = missing
        return _reply(payload)

    return _run(action)


@tool("get_metric_series", args_schema=MetricSeriesInput)
def get_metric_series(
    metric_name: str,
    granularity: str = DEFAULT_GRANULARITY,
    from_date: str | None = None,
    to_date: str | None = None,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    How a metric moved over time: one value per period (the last day of each month, Nepali month,
    week or day), totalled over your branches, with the change from the previous period and a
    summary (first, last, total change, highest, lowest). Use this for every trend or "over time"
    question about a metric.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        points = service.get_metric_series(metric_name, granularity, from_date, to_date, branches)
        if not points:
            return _no_data()
        payload = {
            "metric": metric_name,
            "granularity": granularity,
            "summary": _series_summary(points),
            "points": _with_changes(points, granularity),
        }
        if _is_flow(metric_name):
            payload["note"] = FLOW_SERIES_NOTE
        return _reply(payload)

    return _run(action)


@tool("get_largest_changes", args_schema=LargestChangesInput)
def get_largest_changes(
    metric_name: str,
    top_n: int = 5,
    direction: str = "both",
    from_date: str | None = None,
    to_date: str | None = None,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    The days with the biggest day-over-day change of a metric, totalled over your branches.
    Use it for "biggest jump", "largest drop", "most volatile day" questions.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        rows = service.get_largest_daily_changes(
            metric_name, top_n, direction, from_date, to_date, branches
        )
        if not rows:
            return _no_data()
        days = [
            {
                "date_ad": row["date_ad"],
                "value": _num(row["value"]),
                "change": _num(row["change"]),
                "change_pct": _change_pct(row["change"], row["value"] - row["change"]),
            }
            for row in rows
        ]
        return _reply({"metric": metric_name, "direction": direction, "days": days})

    return _run(action)


@tool("get_head_breakdown", args_schema=BreakdownInput)
def get_head_breakdown(
    group_code: str,
    date: str | None = None,
    top_n: int = DEFAULT_TOP_N,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    What an account group is made of: every account head under the group, largest first, with its
    balance and share of the group, totalled over your branches. No amount is counted twice. Use
    it for "breakdown", "composition", "mix", "top N products/heads" and "largest expense" questions.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        rows = service.get_head_breakdown(group_code, date, branches)
        if not rows:
            return _no_data()
        total = sum(row["balance"] or 0 for row in rows)
        listed = rows[: max(1, min(top_n, MAX_LISTED_ITEMS))]
        others = rows[len(listed) :]
        payload: dict[str, Any] = {
            "group_code": group_code,
            "date_ad": rows[0]["date_ad"],
            "group_total": _num(total),
            "heads": [
                {
                    "head_code": row["head_code"],
                    "name": row["head_name_clean"],
                    "balance": _num(row["balance"]),
                    "share_pct": _pct(row["balance"], total),
                }
                for row in listed
            ],
        }
        if others:
            payload["other_heads"] = len(others)
            payload["other_total"] = _num(sum(row["balance"] or 0 for row in others))
        return _reply(payload)

    return _run(action)


@tool("get_account_balance", args_schema=AccountBalanceInput)
def get_account_balance(
    name_contains: str | None = None,
    head_code: str | None = None,
    date: str | None = None,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    The balance of specific account heads (products such as "child saving", "fixed saving",
    "house rent expense"), found by part of their name or by code, totalled over your branches.
    ONE call answers "what is the balance of <account>"; no lookup step is needed. Use `total`
    for the combined balance: heads marked `part_of` are already inside their group.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        rows = service.get_account_balances(name_contains, head_code, date, branches)
        if not rows:
            return NO_ACCOUNT_MATCH
        groups = [row["head_code"] for row in rows if not row["is_leaf"]]
        heads, total = [], Decimal(0)
        for row in rows:
            parent = _matched_parent(row["head_code"], groups)
            if parent is None and row["balance"] is not None:
                total += Decimal(str(row["balance"]))
            heads.append(
                _compact(
                    {
                        "head_code": row["head_code"],
                        "name": row["head_name_clean"],
                        "subcategory": row["financial_subcategory"],
                        "is_group": not row["is_leaf"] or None,
                        "part_of": parent,
                        "balance": _num(row["balance"]),
                    }
                )
            )
        return _reply(
            {
                "date_ad": rows[0]["date_ad"],
                "total": _num(total),
                "total_note": ACCOUNT_TOTAL_NOTE,
                "heads": heads,
            }
        )

    return _run(action)


def _matched_parent(head_code: str, group_codes: list[str]) -> str | None:
    """The matched group this head belongs to, so its balance is not counted twice."""
    for group in group_codes:
        if head_code != group and head_code.startswith(f"{group}."):
            return group
    return None


def _ratio_values(rows: list[dict[str, Any]], names: list[str], branch: str | None) -> list[dict]:
    """Ratios from summed metrics, for all rows or one branch."""
    totals = {
        row["metric_name"]: row["value"]
        for row in rows
        if branch is None or row.get("branch_code") == branch
    }
    out = []
    for name in names:
        numerator, denominator = RATIO_FORMULAS[name]
        entry = {"ratio": name, "value_pct": _pct(totals.get(numerator), totals.get(denominator))}
        if branch is not None:
            entry["branch_code"] = branch
        out.append(_compact(entry))
    return out


def _check_ratio_names(names: list[str]) -> None:
    """Raise ValueError for ratios that do not exist or have no data."""
    unavailable = [n for n in names if n in UNAVAILABLE_RATIOS]
    if unavailable:
        raise ValueError(f"{unavailable} have no data in the database.")
    unknown = [n for n in names if n not in RATIO_FORMULAS]
    if unknown:
        raise ValueError(f"Unknown ratio {unknown}. Available: {sorted(RATIO_FORMULAS)}.")


@tool("get_ratios", args_schema=RatiosInput)
def get_ratios(
    ratio_names: list[str] | None = None,
    date: str | None = None,
    branch_code: str | None = None,
    by_branch: bool = False,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Financial ratios (in %) for the branches you may see, computed from the summed metrics, so the
    value is correct for several branches together. loan_to_deposit is the CD ratio. Use this for
    every ratio question; by_branch=true also gives each branch.
    """

    def action() -> str:
        names = ratio_names or sorted(RATIO_FORMULAS)
        _check_ratio_names(names)
        metrics = sorted({m for n in names for m in RATIO_FORMULAS[n]})
        service, branches = _scoped_service(branch_code, config)
        totals = service.get_metric_totals(metrics, date, branches, by_branch=False)
        if not totals:
            return _no_data()
        payload: dict[str, Any] = {
            "date_ad": totals[0]["date_ad"],
            "ratios": _ratio_values(totals, names, None),
        }
        if by_branch:
            per_branch = service.get_metric_totals(metrics, date, branches, by_branch=True)
            codes = sorted({row["branch_code"] for row in per_branch})
            payload["by_branch"] = [r for c in codes for r in _ratio_values(per_branch, names, c)]
        return _reply(payload)

    return _run(action)


@tool("get_ratio_series", args_schema=RatioSeriesInput)
def get_ratio_series(
    ratio_name: str,
    granularity: str = DEFAULT_GRANULARITY,
    from_date: str | None = None,
    to_date: str | None = None,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    How a ratio moved over time (one value per month, Nepali month, week or day), computed from the
    summed metrics of your branches. Use it for "how has the CD ratio changed" questions.
    """

    def action() -> str:
        _check_ratio_names([ratio_name])
        numerator, denominator = RATIO_FORMULAS[ratio_name]
        service, branches = _scoped_service(branch_code, config)
        top = service.get_metric_series(numerator, granularity, from_date, to_date, branches)
        bottom = {
            p["period"]: p["value"]
            for p in service.get_metric_series(
                denominator, granularity, from_date, to_date, branches
            )
        }
        points = []
        for p in top:
            ratio = _pct(p["value"], bottom.get(p["period"]))
            value = None if ratio is None else Decimal(str(ratio))
            points.append({"period": p["period"], "period_end": p["period_end"], "value": value})
        if not points:
            return _no_data()
        return _reply(
            {
                "ratio": ratio_name,
                "unit": "percent",
                "granularity": granularity,
                "summary": _series_summary(points),
                "points": _with_changes(points, granularity),
            }
        )

    return _run(action)


@tool("get_anomaly_summary", args_schema=AnomalySummaryInput)
def get_anomaly_summary(
    anomaly_type: str = "STATISTICAL_OUTLIER",
    top_n: int = DEFAULT_TOP_N,
    date: str | None = None,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Unusual account heads on one date: how many of each anomaly type, and the strongest ones of the
    chosen type with their balance, 30-day average and z-score. Start here for any anomaly question.
    Note: with only one year of history most heads are flagged 12M_HIGH, so prefer
    STATISTICAL_OUTLIER unless the user asks for highs or lows.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        result = service.get_anomaly_summary(anomaly_type, top_n, date, branches)
        if not result["counts"]:
            return _no_data()
        anomalies = [
            {
                "branch_code": row["branch_code"],
                "head_code": row["head_code"],
                "name": row["head_name_clean"],
                "balance": _num(row["bal_current"]),
                "avg_30d": _num(row["avg_30d"]),
                "zscore_30d": _num(row["zscore_30d"]),
            }
            for row in result["top"]
        ]
        return _reply(
            {
                "date_ad": result["top"][0]["date_ad"] if result["top"] else date,
                "counts": {row["anomaly_type"]: row["count"] for row in result["counts"]},
                "type": anomaly_type,
                "anomalies": anomalies,
            }
        )

    return _run(action)


@tool("check_reconciliation", args_schema=ReconciliationInput)
def check_reconciliation(
    date: str | None = None,
    group_code: str | None = None,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Data-quality check: does every group head's balance equal the sum of its sub-heads? Returns how
    many groups were checked and every group that does NOT match, with both amounts. Use it for
    reconciliation, "do the totals match", ledger consistency questions.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        rows = service.check_reconciliation(date, group_code, branches)
        if not rows:
            return _no_data()
        mismatches = []
        for row in rows:
            difference = (row["group_balance"] or 0) - (row["sub_heads_total"] or 0)
            if abs(difference) > Decimal("0.01"):
                mismatches.append(
                    {
                        "branch_code": row["branch_code"],
                        "group": row["head_name_clean"],
                        "group_balance": _num(row["group_balance"]),
                        "sub_heads_total": _num(row["sub_heads_total"]),
                        "difference": _num(difference),
                    }
                )
        return _reply(
            {
                "date_ad": rows[0]["date_ad"],
                "groups_checked": len(rows),
                "mismatched": len(mismatches),
                "mismatches": mismatches[:MAX_LISTED_ITEMS],
            }
        )

    return _run(action)


@tool("check_data_coverage", args_schema=CoverageInput)
def check_data_coverage(
    from_date: str | None = None,
    to_date: str | None = None,
    branch_code: str | None = None,
    *,
    config: RunnableConfig = None,
) -> str:
    """
    Data-quality check: which calendar days have no data for a branch (missing snapshots), with the
    weekday and whether it was a public holiday. Use it for "missing data", "gaps", "did every day
    load" questions.
    """

    def action() -> str:
        service, branches = _scoped_service(branch_code, config)
        rows = service.check_data_coverage(from_date, to_date, branches)
        missing = [
            _compact(
                {
                    "date_ad": row["date_ad"],
                    "date_bs": row["date_bs"],
                    "day": row["day_name"],
                    "public_holiday": bool(row["is_public_holiday"]) or None,
                    "branch_code": row["branch_code"],
                }
            )
            for row in rows
        ]
        return _reply({"missing_days": len(missing), "first_missing": missing[:MAX_LISTED_ITEMS]})

    return _run(action)


summary_tools = [
    get_metric_totals,
    get_metric_series,
    get_largest_changes,
    get_head_breakdown,
    get_account_balance,
    get_ratios,
    get_ratio_series,
    get_anomaly_summary,
    check_reconciliation,
    check_data_coverage,
]
