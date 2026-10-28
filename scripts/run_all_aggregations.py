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
    - No importers; run manually (``python -m scripts.run_all_aggregations``).

Notes:
    - The SQL is static; the only bound parameter is the date.
"""

from sqlalchemy import text

from app.services.database_service import DatabaseService


def run_aggregations():
    """Refresh all four aggregation procedures for every date found in ``FACT_DAILY_BALANCE``."""
    print("Connecting to the database...", flush=True)
    db = DatabaseService()

    print("Fetching distinct dates from FACT_DAILY_BALANCE...", flush=True)
    with db.engine.connect() as conn:
        dates = conn.execute(
            text("""
            SELECT DISTINCT CONVERT(DATE, CAST(date_id AS VARCHAR(8)), 112) as target_date
            FROM FACT_DAILY_BALANCE
            ORDER BY target_date ASC
        """)
        ).fetchall()
        dates = [d[0] for d in dates]

    total_dates = len(dates)
    if total_dates == 0:
        print(
            "ERROR: FACT_DAILY_BALANCE is empty! Did the ETL script run successfully?", flush=True
        )
        return

    print(
        f"Found {total_dates} distinct dates. Starting backfill of all aggregation tables...",
        flush=True,
    )

    with db.engine.connect() as conn:
        for i, target_date in enumerate(dates, 1):
            if i % 10 == 0 or i == 1 or i == total_dates:
                print(
                    f"  [{i}/{total_dates}] Recomputing aggregations for {target_date}...",
                    flush=True,
                )

            conn.execute(
                text("EXEC sp_RefreshDailyMetrics @target_date = :td"), {"td": target_date}
            )
            conn.execute(
                text("EXEC sp_RefreshRollingStats @target_date = :td"), {"td": target_date}
            )
            conn.execute(text("EXEC sp_RefreshDailyRatios @target_date = :td"), {"td": target_date})
            conn.execute(text("EXEC sp_RefreshCAGR @target_date = :td"), {"td": target_date})
            conn.commit()

    print(
        "\n✅ All aggregation tables (Metrics, Rolling Stats, Ratios, CAGR) have been fully populated!",
        flush=True,
    )


if __name__ == "__main__":
    run_aggregations()
