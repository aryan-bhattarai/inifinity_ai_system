"""Makes the database's metric tables match ``config/metrics.yaml``, the one place formulas live.

Operator tool. By default it only READS: it validates the file against the account heads in the
database, lists what would change per metric (heads added or removed, signs flipped, texts), and
shows each changed metric's total on the latest date before and after, over all branches. It also
checks that the stored figures match the stored formulas (a mismatch means an earlier change was
applied without a recompute).

    python -m scripts.apply_metrics                         # dry run, changes nothing
    python -m scripts.apply_metrics --apply                 # write DIM_METRIC_GROUP / MAP_METRIC_ACCOUNT
    python -m scripts.apply_metrics --apply --recompute     # ... and recompute every date
    python -m scripts.apply_metrics --apply --recompute --from-date 2025-07-01

``--apply`` first saves the current definitions to ``data/metric_backups/`` (git-ignored), then
writes all changes in ONE transaction and re-reads them before committing, so a failure leaves
the database as it was. ``--recompute`` re-runs ``sp_RefreshDailyMetrics``,
``sp_RefreshDailyRatios`` and ``sp_RefreshCAGR`` for each date (one commit per date). It WRITES to
the live, shared database: run it off-hours.

Depends on:
    - ``app.metric_definitions``: loading, head resolution and the change plan.
    - ``scripts.admin_db``: administrator connection (the API's logins cannot write these tables).
    - ``scripts.run_all_aggregations``: ``fact_dates`` and ``refresh_dates``.
    - ``sqlalchemy``: bound-parameter statements.

Used by:
    - Run manually from the project root.
    - ``tests/test_metric_definitions.py`` (the pure helpers).

Notes:
    - Every value sent to SQL is a bound parameter; table and procedure names are fixed.
    - Removing or renaming a metric is refused (see ``app.metric_definitions.sync_plan``).
"""

import argparse
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.metric_definitions import MetricCatalog, MetricDefinitionError, get_metric_catalog
from app.metric_definitions.resolver import AccountHead, resolve_catalog
from app.metric_definitions.sync_plan import (
    Mapping,
    MetricChange,
    StoredMetric,
    SyncPlan,
    build_sync_plan,
    metric_totals,
)
from scripts.admin_db import admin_engine
from scripts.run_all_aggregations import METRIC_PROCEDURES, fact_dates, refresh_dates

ROOT = Path(__file__).resolve().parents[1]
BACKUP_DIR = ROOT / "data" / "metric_backups"
MAX_LISTED_HEADS = 12
# A stored figure may differ from the recomputed one by rounding only.
FIGURE_TOLERANCE = Decimal("0.01")


# --- Reading the database ---


def read_heads(conn: Connection) -> tuple[AccountHead, ...]:
    """Every account head with its leaf flag."""
    rows = conn.execute(text("SELECT head_code, is_leaf FROM DIM_ACCOUNT_HEAD")).fetchall()
    return tuple(AccountHead(code=row[0], is_leaf=bool(row[1])) for row in rows)


def read_stored_metrics(conn: Connection) -> dict[str, StoredMetric]:
    """Metric name -> the texts stored in ``DIM_METRIC_GROUP``."""
    rows = conn.execute(
        text(
            "SELECT metric_name, metric_description, calculation_rule, guardrail_note "
            "FROM DIM_METRIC_GROUP"
        )
    ).fetchall()
    return {row[0]: StoredMetric(row[1], row[2], row[3]) for row in rows}


def read_stored_mapping(conn: Connection) -> Mapping:
    """Metric name -> (head code -> sign) from ``MAP_METRIC_ACCOUNT``."""
    rows = conn.execute(
        text(
            "SELECT mg.metric_name, ah.head_code, ma.sign_multiplier FROM MAP_METRIC_ACCOUNT ma "
            "JOIN DIM_METRIC_GROUP mg ON mg.metric_group_id = ma.metric_group_id "
            "JOIN DIM_ACCOUNT_HEAD ah ON ah.account_head_id = ma.account_head_id"
        )
    ).fetchall()
    mapping: Mapping = {}
    for name, code, sign in rows:
        mapping.setdefault(name, {})[code] = int(sign)
    return mapping


def read_latest_balances(conn: Connection) -> tuple[int | None, dict[str, Decimal]]:
    """The latest fact date id and head code -> balance on it, summed over all branches."""
    latest = conn.execute(text("SELECT MAX(date_id) FROM FACT_DAILY_BALANCE")).scalar()
    rows = conn.execute(
        text(
            "SELECT ah.head_code, SUM(f.bal_current) FROM FACT_DAILY_BALANCE f "
            "JOIN DIM_ACCOUNT_HEAD ah ON ah.account_head_id = f.account_head_id "
            "WHERE f.date_id = :d GROUP BY ah.head_code"
        ),
        {"d": latest},
    ).fetchall()
    return latest, {row[0]: Decimal(row[1]) for row in rows}


def read_stored_figures(conn: Connection, date_id: int | None) -> dict[str, Decimal]:
    """Metric name -> the figure stored in ``AGG_DAILY_METRICS`` on one date, all branches."""
    rows = conn.execute(
        text(
            "SELECT mg.metric_name, SUM(m.metric_value) FROM AGG_DAILY_METRICS m "
            "JOIN DIM_METRIC_GROUP mg ON mg.metric_group_id = m.metric_group_id "
            "WHERE m.date_id = :d GROUP BY mg.metric_name"
        ),
        {"d": date_id},
    ).fetchall()
    return {row[0]: Decimal(row[1]) for row in rows}


# --- Report ---


def money(value: Decimal) -> str:
    """An amount with thousands separators and two decimals."""
    return f"{value:,.2f}"


def head_list(codes: tuple[str, ...]) -> str:
    """Head codes for a report line, shortened when there are many."""
    shown = ", ".join(codes[:MAX_LISTED_HEADS])
    rest = len(codes) - MAX_LISTED_HEADS
    return f"{shown} (+{rest} more)" if rest > 0 else shown


def describe_change(change: MetricChange) -> list[str]:
    """Report lines for one metric's change."""
    lines = [f"* {change.name}" + (" (NEW metric)" if change.is_new else "")]
    if change.added:
        lines.append(f"    heads added:   {head_list(change.added)}")
    if change.removed:
        lines.append(f"    heads removed: {head_list(change.removed)}")
    if change.sign_flipped:
        lines.append(f"    sign flipped:  {head_list(change.sign_flipped)}")
    if change.text_changed:
        lines.append(f"    text updated:  {', '.join(change.text_changed)}")
    return lines


def impact_lines(
    plan: SyncPlan, before: dict[str, Decimal], after: dict[str, Decimal], date_id: int | None
) -> list[str]:
    """Before / after totals of the metrics whose figures change, on the latest date."""
    if not plan.formula_changes:
        return []
    lines = ["", f"Effect on {date_id}, all branches together:"]
    for change in plan.formula_changes:
        old, new = before.get(change.name, Decimal(0)), after[change.name]
        lines.append(f"    {change.name}: {money(old)} -> {money(new)} (change {money(new - old)})")
    return lines


def stale_figure_lines(stored: dict[str, Decimal], expected: dict[str, Decimal]) -> list[str]:
    """Metrics whose stored figure does not match their stored formula (a missed recompute)."""
    stale = [
        name
        for name, value in expected.items()
        if abs(stored.get(name, Decimal(0)) - value) > FIGURE_TOLERANCE
    ]
    if not stale:
        return ["Stored figures match the stored formulas."]
    return [
        "WARNING: stored figures do not match the stored formulas for "
        f"{', '.join(stale)}. Run with --recompute."
    ]


# --- Writing ---


def save_backup(metrics: dict[str, StoredMetric], mapping: Mapping) -> Path:
    """Writes the current definitions to a timestamped JSON file and returns its path."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    path = BACKUP_DIR / f"metric_definitions_{datetime.now():%Y%m%d_%H%M%S}.local.json"
    document = {
        "metrics": {name: vars(stored) for name, stored in metrics.items()},
        "mapping": mapping,
    }
    path.write_text(json.dumps(document, indent=1, sort_keys=True), encoding="utf-8")
    return path


def write_texts(conn: Connection, catalog: MetricCatalog, plan: SyncPlan) -> None:
    """Inserts new metrics and updates changed texts in ``DIM_METRIC_GROUP``."""
    by_name = {metric.name: metric for metric in catalog.metrics}
    for change in plan.changes:
        metric = by_name[change.name]
        values = {
            "name": metric.name,
            "description": metric.description,
            "rule": metric.calculation_rule,
            "note": metric.note,
        }
        if change.is_new:
            conn.execute(
                text(
                    "INSERT INTO DIM_METRIC_GROUP (metric_name, metric_description, calculation_rule, "
                    "guardrail_note) VALUES (:name, :description, :rule, :note)"
                ),
                values,
            )
        elif change.text_changed:
            conn.execute(
                text(
                    "UPDATE DIM_METRIC_GROUP SET metric_description = :description, "
                    "calculation_rule = :rule, guardrail_note = :note WHERE metric_name = :name"
                ),
                values,
            )


def write_mapping(conn: Connection, name: str, heads: dict[str, int]) -> None:
    """Replaces one metric's rows in ``MAP_METRIC_ACCOUNT``."""
    group_id = conn.execute(
        text("SELECT metric_group_id FROM DIM_METRIC_GROUP WHERE metric_name = :name"),
        {"name": name},
    ).scalar_one()
    conn.execute(text("DELETE FROM MAP_METRIC_ACCOUNT WHERE metric_group_id = :g"), {"g": group_id})
    conn.execute(
        text(
            "INSERT INTO MAP_METRIC_ACCOUNT (metric_group_id, account_head_id, sign_multiplier) "
            "SELECT :g, account_head_id, :sign FROM DIM_ACCOUNT_HEAD WHERE head_code = :code"
        ),
        [{"g": group_id, "sign": sign, "code": code} for code, sign in heads.items()],
    )


def apply_plan(conn: Connection, catalog: MetricCatalog, plan: SyncPlan, wanted: Mapping) -> None:
    """Writes the plan and checks the result; the caller's transaction rolls back on error."""
    write_texts(conn, catalog, plan)
    for change in plan.formula_changes:
        write_mapping(conn, change.name, wanted[change.name])
    written = read_stored_mapping(conn)
    wrong = [
        change.name
        for change in plan.formula_changes
        if written.get(change.name) != wanted[change.name]
    ]
    if wrong:
        raise MetricDefinitionError(f"Written rows do not match the file for {', '.join(wrong)}.")


# --- Entry point ---


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Command-line options."""
    parser = argparse.ArgumentParser(description="Apply config/metrics.yaml to the database.")
    parser.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    parser.add_argument("--recompute", action="store_true", help="recompute the stored figures")
    parser.add_argument("--from-date", type=date.fromisoformat, help="recompute from YYYY-MM-DD on")
    args = parser.parse_args(argv)
    if args.from_date and not args.recompute:
        parser.error("--from-date needs --recompute")
    return args


def main(argv: list[str]) -> int:
    """Runs the dry run, and the apply / recompute when asked; returns the exit code."""
    args = parse_args(argv)
    catalog = get_metric_catalog()
    engine = admin_engine()
    with engine.connect() as conn:
        stored_metrics, stored_mapping = read_stored_metrics(conn), read_stored_mapping(conn)
        wanted = resolve_catalog(catalog, read_heads(conn))
        plan = build_sync_plan(catalog, wanted, stored_metrics, stored_mapping)
        latest, balances = read_latest_balances(conn)
        stored_figures = read_stored_figures(conn, latest)

    before, after = metric_totals(stored_mapping, balances), metric_totals(wanted, balances)
    print(
        f"{len(catalog.metrics)} metrics in the file, {sum(map(len, wanted.values()))} head rows."
    )
    print("\n".join(stale_figure_lines(stored_figures, before)))
    if not plan.changes:
        print("The database already matches the file. Nothing to apply.")
    else:
        print(f"\n{len(plan.changes)} metric(s) differ from the database:")
        for change in plan.changes:
            print("\n".join(describe_change(change)))
        print("\n".join(impact_lines(plan, before, after, latest)))

    if args.apply and plan.changes:
        print(f"\nBackup of the current definitions: {save_backup(stored_metrics, stored_mapping)}")
        with engine.begin() as conn:
            apply_plan(conn, catalog, plan, wanted)
        print("Applied.")
        if plan.formula_changes and not args.recompute:
            print("Figures NOT recomputed yet: run again with --recompute.")
    elif plan.changes:
        print("\nDry run: nothing was written. Add --apply to write these changes.")

    if args.recompute:
        with engine.connect() as conn:
            dates = fact_dates(conn, args.from_date)
            print(f"\nRecomputing metrics, ratios and CAGR for {len(dates)} date(s)...")
            refresh_dates(conn, dates, METRIC_PROCEDURES)
        print("Recompute finished.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except MetricDefinitionError as exc:
        sys.exit(f"Not applied: {exc}")
