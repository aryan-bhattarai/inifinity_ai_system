"""Tests for the total balance: the sum of the 90.* account heads, scoped to the user's branches.

Production modules under test: ``CopomisDataService.get_group_balance`` and the
``get_total_balance`` tool in ``app.tools.copomis_tools``. No database is used: the service's
``_execute`` is replaced to capture the SQL and the bound values.
"""

import importlib
import json
import unittest
from decimal import Decimal
from unittest.mock import MagicMock

from app.prompts.balance_prompt import get_balance_prompt
from app.prompts.schema_context import SUPPORTED_METRICS
from app.services.copomis_data_service import CopomisDataService

copomis_tools = importlib.import_module("app.tools.copomis_tools")


def service_returning(rows: list[dict]) -> CopomisDataService:
    """A data service whose queries are captured and answered with ``rows``."""
    service = CopomisDataService(db=MagicMock())
    service._execute = MagicMock(return_value=rows)
    return service


def config_for(branches: list[str], all_branches: bool) -> dict:
    """A tool config carrying a user context like the one the API builds from the token."""
    context = {
        "user_id": "u1",
        "full_name": "User",
        "allowed_branches": branches,
        "all_branches": all_branches,
        "client_id": "demo",
    }
    return {"configurable": {"user_context": context}}


def run_tool(rows: list[dict], args: dict, config: dict) -> tuple[str, MagicMock]:
    """Runs the tool with a fake service; returns its text and the fake service."""
    service = MagicMock()
    service.get_group_balance.return_value = rows
    original = copomis_tools._data_service
    copomis_tools._data_service = lambda ctx: service
    try:
        return copomis_tools.get_total_balance.invoke(args, config=config), service
    finally:
        copomis_tools._data_service = original


class GroupBalanceQueryTests(unittest.TestCase):
    def test_it_sums_the_sub_heads_of_the_group_and_not_the_group_row(self) -> None:
        service = service_returning([])
        service.get_group_balance("90", date_ad="2025-07-15")
        sql, params = service._execute.call_args.args
        self.assertIn("SUM(bal_current)", sql)
        self.assertIn("head_code LIKE :head_pattern", sql)
        self.assertEqual(params["head_pattern"], "90.%")

    def test_values_are_bound_and_never_written_into_the_sql(self) -> None:
        service = service_returning([])
        service.get_group_balance("90", date_ad="2025-07-15", branch_code=["001", "002"])
        sql, params = service._execute.call_args.args
        self.assertNotIn("2025-07-15", sql)
        self.assertNotIn("'001'", sql)
        self.assertEqual((params["date_ad"], params["branch_code_0"]), ("2025-07-15", "001"))

    def test_without_a_date_the_latest_date_is_used(self) -> None:
        service = service_returning([])
        service.get_group_balance("90")
        self.assertIn("SELECT MAX(date_ad)", service._execute.call_args.args[0])

    def test_bad_input_is_rejected(self) -> None:
        service = service_returning([])
        for bad in ({"group_code": "90; DROP"}, {"group_code": "90", "date_ad": "x"}):
            with self.assertRaises(ValueError):
                service.get_group_balance(**bad)
        service._execute.assert_not_called()


class TotalBalanceToolTests(unittest.TestCase):
    rows = [
        {"date_ad": "2025-07-15", "branch_code": "001", "balance": Decimal("9455415.27")},
        {"date_ad": "2025-07-15", "branch_code": "002", "balance": Decimal("26236023.45")},
    ]

    def test_all_branch_user_gets_the_sum_and_the_split(self) -> None:
        text, service = run_tool(self.rows, {}, config_for([], True))
        result = json.loads(text)
        self.assertEqual(Decimal(result["total_balance"]), Decimal("35691438.72"))
        self.assertEqual(len(result["by_branch"]), 2)
        self.assertIsNone(service.get_group_balance.call_args.kwargs["branch_code"])

    def test_branch_user_is_limited_to_their_branch(self) -> None:
        text, service = run_tool(self.rows[:1], {}, config_for(["001"], False))
        result = json.loads(text)
        self.assertEqual(service.get_group_balance.call_args.kwargs["branch_code"], ["001"])
        self.assertNotIn("by_branch", result)

    def test_asking_for_a_branch_outside_the_rights_is_refused_before_any_query(self) -> None:
        text, service = run_tool(self.rows, {"branch_code": "002"}, config_for(["001"], False))
        self.assertIn("ACCESS_DENIED", text)
        service.get_group_balance.assert_not_called()

    def test_without_a_user_context_nothing_runs(self) -> None:
        text, service = run_tool(self.rows, {}, {"configurable": {}})
        self.assertIn("ACCESS_DENIED", text)
        service.get_group_balance.assert_not_called()

    def test_no_rows_says_the_data_is_missing(self) -> None:
        text, _ = run_tool([], {"date": "2030-01-01"}, config_for([], True))
        self.assertTrue(text.startswith("ERROR_NO_DATA_FOUND"))


class PromptDefinitionTests(unittest.TestCase):
    def test_every_prompt_with_the_glossary_defines_balance(self) -> None:
        self.assertIn("90.* account heads", SUPPORTED_METRICS)

    def test_the_balance_prompt_names_the_tool(self) -> None:
        self.assertIn("`get_total_balance`", get_balance_prompt())

    def test_the_tool_is_registered(self) -> None:
        names = {tool.name for tool in importlib.import_module("app.tools").all_tools}
        self.assertIn("get_total_balance", names)


if __name__ == "__main__":
    unittest.main()
