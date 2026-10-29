"""Tests for the quick-question handler: branch scoping, tenant data source and SQL binding.

Runs the real handler against an in-memory SQLite database holding ``vw_MetricSnapshot`` and
``DIM_BRANCH``. Covers: a branch user's totals cover only their branches; a head-office user's
totals cover every active branch; ratios use the user's branches; comparisons need rights to both
branches; a client without a configured data source is denied; branch codes are bound parameters,
never interpolated; unknown question ids are rejected.

Production modules under test: ``app.api.quick_questions_handler``,
``app.tenancy.data_source`` and ``app.services.user_service`` (``UserContext``).

Depends on:
    - ``app.api.quick_questions_handler``: handler under test, with ``get_data_source_resolver``
      patched to a ``SingleDatabaseResolver`` over the SQLite engine.
    - ``app.services.user_service``, ``app.tenancy.data_source``: user context and resolver.
    - ``sqlalchemy``: SQLite engine with a static pool.

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.api import quick_questions_handler as handler
from app.services.user_service import UserContext
from app.tenancy.data_source import SingleDatabaseResolver, parse_client_ids

DATE = "2025-07-15"
HEAD = UserContext("sita", "Sita", (), client_id="bank-a", all_branches=True)
BRANCH_001 = UserContext("ram", "Ram", ("001",), client_id="bank-a")
BRANCHES_001_002 = UserContext("asha", "Asha", ("001", "002"), client_id="bank-a")
OTHER_CLIENT = UserContext("x", "X", ("001",), client_id="bank-z")


class QuickQuestionTests(unittest.TestCase):
    """Handler behaviour over a SQLite fixture with three active branches and one inactive."""

    def setUp(self) -> None:
        engine = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE vw_MetricSnapshot (metric_name TEXT, branch_code TEXT, date_ad TEXT, metric_value REAL)"
                )
            )
            conn.execute(text("CREATE TABLE DIM_BRANCH (branch_code TEXT, is_active INTEGER)"))
            for code in ("001", "002", "003"):
                conn.execute(text("INSERT INTO DIM_BRANCH VALUES (:c, 1)"), {"c": code})
            conn.execute(text("INSERT INTO DIM_BRANCH VALUES ('099', 0)"))
            rows = [
                ("Total Deposits", "001", 100.0),
                ("Total Deposits", "002", 200.0),
                ("Total Deposits", "003", 400.0),
                ("Total Loans", "001", 50.0),
                ("Total Loans", "002", 100.0),
                ("Total Loans", "003", 200.0),
            ]
            for metric, branch, value in rows:
                conn.execute(
                    text("INSERT INTO vw_MetricSnapshot VALUES (:m, :b, :d, :v)"),
                    {"m": metric, "b": branch, "d": DATE, "v": value},
                )
        resolver = SingleDatabaseResolver(
            lambda: SimpleNamespace(engine=engine), parse_client_ids("bank-a")
        )
        patcher = patch.object(handler, "get_data_source_resolver", lambda: resolver)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_branch_user_totals_cover_only_their_branches(self) -> None:
        self.assertIn("Rs. 100.00", handler.execute_quick_question("q1", BRANCH_001, DATE))
        self.assertIn("Rs. 300.00", handler.execute_quick_question("q1", BRANCHES_001_002, DATE))

    def test_head_office_totals_cover_every_active_branch(self) -> None:
        self.assertIn("Rs. 700.00", handler.execute_quick_question("q1", HEAD, DATE))
        self.assertIn("Rs. 350.00", handler.execute_quick_question("q2", HEAD, DATE))

    def test_ratio_uses_the_users_branches(self) -> None:
        self.assertIn("50.00%", handler.execute_quick_question("q3", BRANCH_001, DATE))

    def test_comparison_needs_rights_to_both_branches(self) -> None:
        self.assertIn("Access Denied", handler.execute_quick_question("q4", BRANCH_001, DATE))
        self.assertIn("Rs. 200.00", handler.execute_quick_question("q4", BRANCHES_001_002, DATE))
        self.assertIn("Rs. 200.00", handler.execute_quick_question("q4", HEAD, DATE))

    def test_client_without_a_data_source_is_denied(self) -> None:
        self.assertIn("Access Denied", handler.execute_quick_question("q1", OTHER_CLIENT, DATE))

    def test_branch_codes_are_bound_not_interpolated(self) -> None:
        hostile = UserContext("u", "U", ("001') OR 1=1 --",), client_id="bank-a")
        answer = handler.execute_quick_question("q1", hostile, DATE)
        self.assertIn(handler.NO_DATA_TEXT, answer)
        self.assertNotIn("Rs.", answer)

    def test_without_a_date_the_latest_date_of_the_users_branches_is_used(self) -> None:
        answer = handler.execute_quick_question("q1", BRANCH_001)
        self.assertIn(f"As of {DATE}", answer)
        self.assertIn("Rs. 100.00", answer)

    def test_no_rows_say_no_data_instead_of_zero(self) -> None:
        for question_id in ("q1", "q2", "q3"):
            answer = handler.execute_quick_question(question_id, BRANCH_001, "2020-01-01")
            self.assertIn(handler.NO_DATA_TEXT, answer)
            self.assertNotIn("0.00", answer)
        answer = handler.execute_quick_question("q4", BRANCHES_001_002, "2020-01-01")
        self.assertIn(handler.NO_DATA_TEXT, answer)

    def test_unknown_question_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            handler.execute_quick_question("q9", BRANCH_001, DATE)


if __name__ == "__main__":
    unittest.main()
