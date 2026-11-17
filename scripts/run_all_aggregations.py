"""Backfill every aggregation table by re-running the refresh stored procedures for all dates.

Reads the distinct dates in ``FACT_DAILY_BALANCE`` and, for each date in ascending order, executes
``sp_RefreshDailyMetrics``, ``sp_RefreshRollingStats``, ``sp_RefreshDailyRatios`` and
``sp_RefreshCAGR``, committing after each date. Progress is printed every 10 dates. It prints an
error and returns if the fact table is empty (the ETL did not run).

This script WRITES to the LIVE SQL Server database (it recomputes the aggregation tables) and can
run for a long time. Run it only against the intended database, after the ETL load.

Depends on:
    - ``app.services.database_service``: ``DatabaseService`` provides the SQLAlchemy engine.
    - ``sqlalchemy``: ``text`` for the raw ``SELECT`` and ``EXEC`` statements.

Used by:
    - Run manually (``python -m scripts.run_all_aggregations``).
    - ``scripts.apply_metrics``: ``fact_dates`` and ``refresh_dates`` recompute after a metric
      change (metrics, ratios and CAGR only; rolling stats are per head and do not change).

Notes:
    - The SQL is static; the procedure names come from the fixed tuples below and the only bound
      parameter is the date.
"""

from datetime import date

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.services.database_service import DatabaseService

METRICS_PROCEDURE = "sp_RefreshDailyMetrics"
ROLLING_PROCEDURE = "sp_RefreshRollingStats"
RATIOS_PROCEDURE = "sp_RefreshDailyRatios"
CAGR_PROCEDURE = "sp_RefreshCAGR"
ALL_PROCEDURES = (METRICS_PROCEDURE, ROLLING_PROCEDURE, RATIOS_PROCEDURE, CAGR_PROCEDURE)
# What depends on MAP_METRIC_ACCOUNT, in dependency order.
METRIC_PROCEDURES = (METRICS_PROCEDURE, RATIOS_PROCEDURE, CAGR_PROCEDURE)
PROGRESS_EVERY = 10


def fact_dates(conn: Connection, from_date: date | None = None) -> list[date]:
    """Distinct dates in ``FACT_DAILY_BALANCE``, ascending, from ``from_date`` on if given."""
    rows = conn.execute(
        text("""
        SELECT DISTINCT CONVERT(DATE, CAST(date_id AS VARCHAR(8)), 112) AS target_date
        FROM FACT_DAILY_BALANCE
        ORDER BY target_date ASC
    """)
    ).fetchall()
    dates = [row[0] for row in rows]
    return [d for d in dates if from_date is None or d >= from_date]


def refresh_dates(
    conn: Connection, dates: list[date], procedures: tuple[str, ...] = ALL_PROCEDURES
) -> None:
    """Runs ``procedures`` for every date in order, committing after each date."""
    total = len(dates)
    for i, target_date in enumerate(dates, 1):
        if i % PROGRESS_EVERY == 0 or i == 1 or i == total:
            print(f"  [{i}/{total}] Recomputing aggregations for {target_date}...", flush=True)
        for procedure in procedures:
            conn.execute(text(f"EXEC {procedure} @target_date = :td"), {"td": target_date})
        conn.commit()


def run_aggregations() -> None:
    """Refresh all four aggregation procedures for every date found in ``FACT_DAILY_BALANCE``."""
    print("Connecting to the database...", flush=True)
    db = DatabaseService()

    print("Fetching distinct dates from FACT_DAILY_BALANCE...", flush=True)
    with db.engine.connect() as conn:
        dates = fact_dates(conn)

    if not dates:
        print(
            "ERROR: FACT_DAILY_BALANCE is empty! Did the ETL script run successfully?", flush=True
        )
        return

    print(
        f"Found {len(dates)} distinct dates. Starting backfill of all aggregation tables...",
        flush=True,
    )
    with db.engine.connect() as conn:
        refresh_dates(conn, dates)

    print(
        "\n✅ All aggregation tables (Metrics, Rolling Stats, Ratios, CAGR) have been fully populated!",
        flush=True,
    )


if __name__ == "__main__":
    run_aggregations()
