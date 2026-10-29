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
    - ``date_ad`` defaults to the latest date with data for the user's branches (not a fixed
      date); when there are no rows the answer says so instead of showing 0.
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

QUICK_QUESTION_IDS = frozenset(q["id"] for q in QUICK_QUESTIONS)
COMPARED_BRANCHES = ("001", "002")
NO_DATA_TEXT = "No data is available"
ISO_DATE_LENGTH = 10
_ACTIVE_BRANCHES_SQL = text("SELECT branch_code FROM DIM_BRANCH WHERE is_active = 1")
_LATEST_DATE_SQL = text(
    "SELECT MAX(date_ad) FROM vw_MetricSnapshot WHERE branch_code IN :branch_codes"
).bindparams(bindparam("branch_codes", expanding=True))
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


def _latest_date(conn: Connection, branch_codes: list[str]) -> str | None:
    """The latest date with metric data for these branches, or None when there is none."""
    latest = conn.execute(_LATEST_DATE_SQL, {"branch_codes": branch_codes}).scalar()
    return None if latest is None else str(latest)[:ISO_DATE_LENGTH]


def _no_data(title: str, date_ad: str | None) -> str:
    """The answer when the database has no rows for the question."""
    when = f" on {date_ad}" if date_ad else ""
    return f"### {title}\n\n{NO_DATA_TEXT}{when}."


def execute_quick_question(question_id: str, user: UserContext, date_ad: str | None = None) -> str:
    """Executes the optimized SQL query for a quick question and returns a markdown response.

    Without ``date_ad`` the latest date with data for the user's branches is used.
    """
    if question_id not in QUICK_QUESTION_IDS:
        raise ValueError(f"Unknown quick question ID: {question_id}")

    try:
        database = get_data_source_resolver().for_client(user.client_id)
    except UnknownDataSourceError:
        return "⚠️ **Access Denied**: No data source is available for your organization."

    with database.engine.connect() as conn:
        branch_codes = _branch_codes(conn, user)
        if date_ad is None:
            date_ad = _latest_date(conn, branch_codes)
        params = {"date_ad": date_ad, "branch_codes": branch_codes}

        if question_id == "q1":
            title = "Total Deposits"
            result = (
                None
                if date_ad is None
                else conn.execute(_read_sql("q1_total_deposits.sql"), params).scalar()
            )
            if result is None:
                return _no_data(title, date_ad)
            return f"### {title}\n\nAs of {date_ad}, the total accumulated deposits for your authorized branches stand at **Rs. {float(result):,.2f}**."

        if question_id == "q2":
            title = "Total Loans"
            result = (
                None
                if date_ad is None
                else conn.execute(_read_sql("q2_total_loans.sql"), params).scalar()
            )
            if result is None:
                return _no_data(title, date_ad)
            return f"### {title}\n\nAs of {date_ad}, the total loans disbursed for your authorized branches stand at **Rs. {float(result):,.2f}**."

        if question_id == "q3":
            title = "Credit-Deposit (CD) Ratio"
            result = (
                None
                if date_ad is None
                else conn.execute(_read_sql("q3_cd_ratio.sql"), params).scalar()
            )
            if result is None:
                return _no_data(title, date_ad)
            return f"### {title}\n\nAs of {date_ad}, the Credit-Deposit (CD) Ratio across your authorized branches is **{float(result):.2f}%**."

        # q4: Branch Comparison requires access to BOTH branches
        if not all(user.has_access(code) for code in COMPARED_BRANCHES):
            return "⚠️ **Access Denied**: You do not have permission to view data for both Branch 001 and Branch 002."

        title = "Deposit Comparison: Branch 001 vs Branch 002"
        rows = (
            []
            if date_ad is None
            else conn.execute(
                _read_sql("q4_branch_comparison.sql"), {"date_ad": date_ad}
            ).fetchall()
        )
        values = {str(row[0]): float(row[1]) for row in rows if row[1] is not None}
        if not values:
            return _no_data(title, date_ad)
        lines = [
            f"- **Branch {code}**: "
            + (f"Rs. {values[code]:,.2f}" if code in values else NO_DATA_TEXT)
            for code in COMPARED_BRANCHES
        ]
        return f"### {title}\n\n" + "\n".join(lines) + f"\n\n*(As of {date_ad})*"
