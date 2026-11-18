"""Tests for Nepali months, month ends, the fiscal-year-to-date change and the no-data reply.

Production modules under test: ``app.models.nepali_calendar`` (month spellings),
``get_date_info`` in ``app.tools.copomis_tools`` and ``CopomisDataService.get_date_info`` (a month
is looked up by its number), the month names written by ``database/migration/
6_dim_date_month_names.sql`` and ``1_master_etl.sql`` (must match the calendar module), the
fiscal-year opening of ``sp_RefreshDailyMetrics.sql``, the shared prompt rules
(``app.prompts.schema_context``, ``balance_prompt``) and ``graceful_fallback_node``. No database:
the data service is a mock or captures its SQL.
"""

import importlib
import re
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from langchain_core.messages import HumanMessage, ToolMessage

from app.agent.nodes.graceful_fallback_node import (
    NO_DATA_REPLY,
    TECHNICAL_ISSUE_REPLY,
    graceful_fallback_node,
)
from app.models.nepali_calendar import BS_MONTHS, month_number
from app.prompts.balance_prompt import get_balance_prompt
from app.prompts.schema_context import NEPAL_CALENDAR_RULES, STOCK_VS_FLOW_RULES
from app.services.copomis_data_service import CopomisDataService

copomis_tools = importlib.import_module("app.tools.copomis_tools")

ROOT = Path(__file__).resolve().parents[1]
CONFIG = {
    "configurable": {
        "user_context": {
            "user_id": "u1",
            "full_name": "User",
            "allowed_branches": [],
            "all_branches": True,
            "client_id": "demo",
        }
    }
}
DATE_ROW = {"date_ad": "2025-06-11", "date_bs": "2082-02-28", "is_month_end_bs": True}


def run_date_info(args: dict) -> tuple[str, MagicMock]:
    """Runs ``get_date_info`` with a fake data service; returns its text and the fake."""
    service = MagicMock()
    service.get_date_info.return_value = [DATE_ROW]
    with patch.object(copomis_tools, "_data_service", return_value=service):
        return copomis_tools.get_date_info.invoke(args, config=CONFIG), service


def stored_month_names(path: str) -> dict[int, str]:
    """Month number -> name from the ``WHEN n THEN 'NAME'`` pairs of a SQL file."""
    sql = (ROOT / path).read_text(encoding="utf-8")
    return {int(n): name for n, name in re.findall(r"WHEN (\d+) THEN '([A-Z]+)'", sql)}


class MonthSpellingTests(unittest.TestCase):
    def test_common_spellings_find_their_month(self) -> None:
        for spelling, number in (("Jestha", 2), ("JETH", 2), (" asar ", 3), ("Poush", 9)):
            with self.subTest(spelling):
                self.assertEqual(number, month_number(spelling))

    def test_an_unknown_name_is_none(self) -> None:
        self.assertIsNone(month_number("Smarch"))


class DateInfoToolTests(unittest.TestCase):
    def test_a_month_is_looked_up_by_its_number(self) -> None:
        text, service = run_date_info({"fiscal_year_bs": "2081/82", "month_name_bs": "Jeth"})

        kwargs = service.get_date_info.call_args.kwargs
        self.assertEqual((2, "2081/82"), (kwargs["month_bs"], kwargs["fiscal_year_bs"]))
        self.assertIn("2082-02-28", text)

    def test_an_unknown_month_is_named_and_nothing_is_queried(self) -> None:
        text, service = run_date_info({"month_name_bs": "Smarch"})

        self.assertTrue(text.startswith("UNKNOWN_MONTH"))
        self.assertIn("Jestha", text)
        service.get_date_info.assert_not_called()

    def test_the_service_filters_on_the_month_number(self) -> None:
        service = CopomisDataService(db=MagicMock())
        service._execute = MagicMock(return_value=[])

        service.get_date_info(month_bs=2)

        sql, params = service._execute.call_args.args
        self.assertIn("month_bs = :month_bs", sql)
        self.assertEqual(2, params["month_bs"])
        with self.assertRaises(ValueError):
            service.get_date_info(month_bs=13)


class StoredMonthNameTests(unittest.TestCase):
    """The database names come from the month number and match the calendar module."""

    expected = {number: names[0].upper() for number, names in BS_MONTHS.items()}

    def test_the_migration_sets_every_name_from_the_number(self) -> None:
        self.assertEqual(
            self.expected, stored_month_names("database/migration/6_dim_date_month_names.sql")
        )

    def test_the_etl_derives_the_name_from_the_number(self) -> None:
        sql = (ROOT / "database/migration/1_master_etl.sql").read_text(encoding="utf-8")

        self.assertEqual(self.expected, stored_month_names("database/migration/1_master_etl.sql"))
        self.assertNotIn("c.NEP_MONTH", sql)


class FiscalYearToDateTests(unittest.TestCase):
    sql = (ROOT / "database/stored_procedure/sp_RefreshDailyMetrics.sql").read_text(
        encoding="utf-8"
    )

    def test_the_change_is_against_the_first_day_of_the_fiscal_year(self) -> None:
        for clause in (
            "fy_day.fiscal_year_bs = cur_day.fiscal_year_bs",
            "chg_fytd_abs\t\t= m.metric_value - fo.metric_value",
            "ABS(fo.metric_value)",
        ):
            with self.subTest(clause):
                self.assertIn(clause, self.sql)

    def test_running_totals_get_no_opening(self) -> None:
        self.assertIn("ah.is_cumulative_fy = 0", self.sql)
        self.assertIn("AND k.is_flow = 0", self.sql)

    def test_a_running_totals_day_and_month_stay_inside_its_fiscal_year(self) -> None:
        same_year = r"k\.is_flow = 0 OR d\d\.fiscal_year_bs = cur_day\.fiscal_year_bs"

        self.assertEqual(2, len(re.findall(same_year, self.sql)))  # previous day and month end
        self.assertEqual(2, self.sql.count("CASE WHEN k.is_flow = 1 THEN 0 END"))  # start at 0


class FlowToolOutputTests(unittest.TestCase):
    """A running total is named for what it is, so it is never read as a month's amount."""

    def test_income_is_labelled_year_to_date_with_the_months_own_amount(self) -> None:
        summary_tools = importlib.import_module("app.tools.summary_tools")
        row = {
            "metric_name": "Total Income",
            "value": 24966468.69,
            "chg_day_abs": 66732.30,
            "chg_month_abs": 1129475.96,
            "chg_yoy_abs": None,
            "chg_fytd_abs": None,
        }

        out = summary_tools._metric_row(row)

        self.assertEqual(24966468.69, out["fiscal_year_to_date"])
        self.assertEqual(1129475.96, out["bs_month_to_date"])
        self.assertNotIn("value", out)
        self.assertNotIn("change_month_pct", out)

    def test_a_balance_keeps_its_value_and_changes(self) -> None:
        summary_tools = importlib.import_module("app.tools.summary_tools")
        row = {"metric_name": "Total Deposits", "value": 110, "chg_month_abs": 10}

        out = summary_tools._metric_row(row)

        self.assertEqual(
            (110, 10, 10.0), (out["value"], out["change_month"], out["change_month_pct"])
        )


class MonthOfYearHintTests(unittest.TestCase):
    def test_a_month_with_a_year_gets_its_lookup(self) -> None:
        from app.agent.date_hint import find_bs_months, format_date_hint

        self.assertEqual(((2082, "Jestha"),), find_bs_months("What was income in Jeth 2082?"))
        self.assertEqual(((2082, "Ashadh"),), find_bs_months("loans at the end of Asar 2082"))
        self.assertIn("year_bs=2081, month_name_bs='Poush'", format_date_hint("2081 Poush income"))

    def test_a_full_date_is_not_read_as_a_month_too(self) -> None:
        from app.agent.date_hint import find_bs_months

        self.assertEqual((), find_bs_months("deposits on 31 Ashadh 2082"))
        self.assertEqual((), find_bs_months("deposits on 2082 Ashadh 31"))


class PromptRuleTests(unittest.TestCase):
    def test_months_are_nepali_and_month_ends_are_looked_up(self) -> None:
        self.assertIn("granularity 'bs_month'", NEPAL_CALENDAR_RULES)
        self.assertIn("Never guess the last day", NEPAL_CALENDAR_RULES)
        self.assertIn("never assume one", NEPAL_CALENDAR_RULES)

    def test_flow_months_and_the_fiscal_year_to_date_are_explained(self) -> None:
        self.assertIn("change_fytd", STOCK_VS_FLOW_RULES)
        self.assertIn("bs_month_to_date on that month's last day", STOCK_VS_FLOW_RULES)

    def test_the_balance_executor_knows_stock_from_flow(self) -> None:
        self.assertIn(STOCK_VS_FLOW_RULES, get_balance_prompt())


class FallbackReplyTests(unittest.TestCase):
    def test_a_withheld_answer_says_no_data_was_found(self) -> None:
        reply = graceful_fallback_node({"answer_grounded": False})["final_output"]

        self.assertEqual(NO_DATA_REPLY, reply)
        self.assertNotIn("technical", reply)

    def test_lookups_that_only_found_nothing_get_the_no_data_reply(self) -> None:
        messages = [
            HumanMessage("What was income in Smarch 2082?"),
            ToolMessage(
                content="UNKNOWN_MONTH: 'Smarch' ...", name="get_date_info", tool_call_id="1"
            ),
            ToolMessage(
                content="ERROR_NO_DATA_FOUND: ...", name="get_metric_totals", tool_call_id="2"
            ),
        ]

        self.assertEqual(
            NO_DATA_REPLY, graceful_fallback_node({"messages": messages})["final_output"]
        )

    def test_a_failed_query_still_says_technical_issue(self) -> None:
        messages = [
            HumanMessage("What are our deposits?"),
            ToolMessage(
                content='{"error":"Query failed: timeout"}',
                name="get_metric_totals",
                tool_call_id="1",
            ),
        ]

        reply = graceful_fallback_node({"messages": messages})["final_output"]

        self.assertEqual(TECHNICAL_ISSUE_REPLY, reply)


class DateInfoYearTests(unittest.TestCase):
    def test_a_month_and_bs_year_are_passed_through(self) -> None:
        _, service = run_date_info({"year_bs": 2082, "month_name_bs": "Asar"})

        kwargs = service.get_date_info.call_args.kwargs
        self.assertEqual((2082, 3), (kwargs["year_bs"], kwargs["month_bs"]))

    def test_a_plain_year_as_fiscal_year_is_refused_with_the_right_field(self) -> None:
        service = CopomisDataService(db=MagicMock())
        service._execute = MagicMock(return_value=[])

        with self.assertRaisesRegex(ValueError, "year_bs"):
            service.get_date_info(fiscal_year_bs="2082")
        service._execute.assert_not_called()


class SeriesMonthNameTests(unittest.TestCase):
    def test_nepali_month_points_carry_the_month_name(self) -> None:
        summary_tools = importlib.import_module("app.tools.summary_tools")
        points = [
            {"period": "2081-04", "period_end": "2024-08-14", "value": 10},
            {"period": "2082-03", "period_end": "2025-07-15", "value": 12},
        ]

        out = summary_tools._with_changes(points, summary_tools.BS_MONTH)

        self.assertEqual(["Shrawan 2081", "Ashadh 2082"], [p["month"] for p in out])

    def test_series_default_to_nepali_months(self) -> None:
        summary_tools = importlib.import_module("app.tools.summary_tools")

        self.assertEqual("bs_month", summary_tools.SeriesInput().granularity)


if __name__ == "__main__":
    unittest.main()
