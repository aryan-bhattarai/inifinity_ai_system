"""Quick questions: fixed button questions answered with pre-written, branch-scoped SQL.

Layer: API helper. ``QUICK_QUESTIONS`` lists the questions shown to the frontend and
``execute_quick_question`` runs the matching ``.sql`` file from ``database/quick-questions-answers``
and renders a markdown answer. No LLM is involved and no SQL comes from the request: the
question id only selects a file. The database is chosen from the caller's client id through the
tenancy resolver, and a client with no data source gets an "Access Denied" message instead of
data. The branch list comes from the verified ``UserContext``: users with a branch list are
limited to it, and all-branch users get the active branches of their own client. Branch codes
and the date are bound parameters (branch codes as an expanding parameter). The comparison
question (q4) additionally requires access to both compared branches.

Depends on:
    - ``app.services.user_service``: ``UserContext`` (branch scope and ``has_access``).
    - ``app.tenancy.data_source``: resolver that maps the client id to a database.
    - ``sqlalchemy``: ``text`` queries, bound parameters, connection type.

Used by:
    - ``app.api.main``: ``/api/chat/quick-questions`` and ``/api/chat/quick`` routes.
    - ``tests.test_quick_questions``: tests the handler with a fake data source.

Notes:
    - ``date_ad`` defaults to a fixed demo date, not the current date.
    - q1 to q3 rely on the SQL files filtering by the bound ``branch_codes``.
"""

import os

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from app.services.user_service import UserContext
from app.tenancy.data_source import UnknownDataSourceError, get_data_source_resolver

# Update questions to match our newly chosen SQL queries
QUICK_QUESTIONS = [
    {
        "id": "q1",
        "question": "What is our total deposit today?",
    },
    {
        "id": "q2",
        "question": "What are our total loans today?",
    },
    {
        "id": "q3",
        "question": "What is our CD Ratio today?",
    },
    {
        "id": "q4",
        "question": "Compare the total deposits between branch 001 and 002.",
    },
]

COMPARED_BRANCHES = ("001", "002")
_ACTIVE_BRANCHES_SQL = text("SELECT branch_code FROM DIM_BRANCH WHERE is_active = 1")
_SQL_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "database",
    "quick-questions-answers",
)


def _read_sql(filename: str):
    """Loads a quick-question query; branch codes are bound as an expanding parameter."""
    with open(os.path.join(_SQL_DIR, filename), "r") as f:
        statement = text(f.read())
    if ":branch_codes" in statement.text:
        statement = statement.bindparams(bindparam("branch_codes", expanding=True))
    return statement


def _branch_codes(conn: Connection, user: UserContext) -> list[str]:
    """Branches the user may see. All-branch users get every active branch of their own client."""
    if not user.all_branches:
        return list(user.allowed_branches)
    return [str(code) for code in conn.execute(_ACTIVE_BRANCHES_SQL).scalars()]


def execute_quick_question(question_id: str, user: UserContext, date_ad: str = "2025-07-15") -> str:
    """Executes the optimized SQL query for a quick question and returns a markdown response."""

    try:
        database = get_data_source_resolver().for_client(user.client_id)
    except UnknownDataSourceError:
        return "⚠️ **Access Denied**: No data source is available for your organization."

    with database.engine.connect() as conn:
        branch_codes = _branch_codes(conn, user)
        params = {"date_ad": date_ad, "branch_codes": branch_codes}

        if question_id == "q1":
            result = conn.execute(_read_sql("q1_total_deposits.sql"), params).scalar()
            val = float(result) if result else 0
            return f"### Total Deposits\n\nAs of {date_ad}, the total accumulated deposits for your authorized branches stand at **Rs. {val:,.2f}**."

        elif question_id == "q2":
            result = conn.execute(_read_sql("q2_total_loans.sql"), params).scalar()
            val = float(result) if result else 0
            return f"### Total Loans\n\nAs of {date_ad}, the total loans disbursed for your authorized branches stand at **Rs. {val:,.2f}**."

        elif question_id == "q3":
            result = conn.execute(_read_sql("q3_cd_ratio.sql"), params).scalar()
            val = float(result) if result else 0
            return f"### Credit-Deposit (CD) Ratio\n\nThe current Credit-Deposit (CD) Ratio across your authorized branches is **{val:.2f}%**."

        elif question_id == "q4":
            # Branch Comparison requires access to BOTH branches
            if not all(user.has_access(code) for code in COMPARED_BRANCHES):
                return "⚠️ **Access Denied**: You do not have permission to view data for both Branch 001 and Branch 002."

            rows = conn.execute(
                _read_sql("q4_branch_comparison.sql"), {"date_ad": date_ad}
            ).fetchall()

            b1_val = 0
            b2_val = 0
            for row in rows:
                if row[0] == "001":
                    b1_val = float(row[1])
                elif row[0] == "002":
                    b2_val = float(row[1])

            return (
                f"### Deposit Comparison: Branch 001 vs Branch 002\n\n"
                f"- **Branch 001**: Rs. {b1_val:,.2f}\n"
                f"- **Branch 002**: Rs. {b2_val:,.2f}\n\n"
                f"*(As of {date_ad})*"
            )

    raise ValueError(f"Unknown quick question ID: {question_id}")
