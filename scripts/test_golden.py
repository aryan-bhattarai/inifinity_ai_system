"""Manual probe of a single golden value: the 30-day z-score of Total Expenses (question Q040).

Runs one read-only ``SELECT`` on ``vw_Anomalies`` through ``DatabaseService`` for branch 001 on
2025-07-15 and prints the rows. The query is executed at import time (module-level code).

This script connects to the LIVE SQL Server database. It is not a pytest test; ``pyproject.toml``
only collects ``tests/``.

Depends on:
    - ``app.services.database_service``: ``DatabaseService`` provides the engine.
    - ``sqlalchemy``: ``text`` for the literal query.

Used by:
    - No importers; run manually (``python -m scripts.test_golden``).

Notes:
    - The SQL is a fixed literal with no user input.
"""

from sqlalchemy import text

from app.services.database_service import DatabaseService

db = DatabaseService()
queries = [
    "SELECT zscore_30d FROM vw_Anomalies WHERE metric_name = 'Total Expenses' AND branch_code = '001' AND date_ad = '2025-07-15'"
]
with db.engine.connect() as conn:
    print("Q040:", conn.execute(text(queries[0])).fetchall())
