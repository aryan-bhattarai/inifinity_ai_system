import sys
import time
from sqlalchemy import text
from app.services.database_service import DatabaseService

def run_aggregations():
    print("Connecting to the database...", flush=True)
    db = DatabaseService()
    
    print("Fetching distinct dates from FACT_DAILY_BALANCE...", flush=True)
    with db.engine.connect() as conn:
        dates = conn.execute(text("""
            SELECT DISTINCT CONVERT(DATE, CAST(date_id AS VARCHAR(8)), 112) as target_date 
            FROM FACT_DAILY_BALANCE
            ORDER BY target_date ASC
        """)).fetchall()
        dates = [d[0] for d in dates]
    
    total_dates = len(dates)
    if total_dates == 0:
        print("ERROR: FACT_DAILY_BALANCE is empty! Did the ETL script run successfully?", flush=True)
        return

    print(f"Found {total_dates} distinct dates. Starting backfill of all aggregation tables...", flush=True)
    
    with db.engine.connect() as conn:
        for i, target_date in enumerate(dates, 1):
            if i % 10 == 0 or i == 1 or i == total_dates:
                print(f"  [{i}/{total_dates}] Recomputing aggregations for {target_date}...", flush=True)
            
            conn.execute(text("EXEC sp_RefreshDailyMetrics @target_date = :td"), {"td": target_date})
            conn.execute(text("EXEC sp_RefreshRollingStats @target_date = :td"), {"td": target_date})
            conn.execute(text("EXEC sp_RefreshDailyRatios @target_date = :td"), {"td": target_date})
            conn.execute(text("EXEC sp_RefreshCAGR @target_date = :td"), {"td": target_date})
            conn.commit()

    print("\n✅ All aggregation tables (Metrics, Rolling Stats, Ratios, CAGR) have been fully populated!", flush=True)

if __name__ == "__main__":
    run_aggregations()
