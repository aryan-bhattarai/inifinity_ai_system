from app.services.database_service import DatabaseService
from sqlalchemy import text

db = DatabaseService()
queries = [
    "SELECT zscore_30d FROM vw_Anomalies WHERE metric_name = 'Total Expenses' AND branch_code = '001' AND date_ad = '2025-07-15'"
]
with db.engine.connect() as conn:
    print("Q040:", conn.execute(text(queries[0])).fetchall())
