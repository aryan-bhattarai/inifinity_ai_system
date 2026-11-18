"""Tests that growth of a flow metric (income, expenses) is the year-on-year change, never a CAGR.

A flow metric is a running total since Shrawan 1, so a growth rate between two of its dates is
meaningless (one day of income against a whole year). Production modules under test: the
``get_cagr`` tool in ``app.tools.copomis_tools`` (no query and a ``NOT_APPLICABLE`` reply for a
flow metric), ``MetricCatalog.find`` in ``app.metric_definitions.models``, the comparison prompt
(``app.prompts.comparison_prompt``) and the year-on-year rule of
``database/stored_procedure/sp_RefreshDailyMetrics.sql`` (matched on the BS calendar). No database
is used: the data service is replaced by a mock.
"""

import importlib
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.metric_definitions import get_metric_catalog
from app.metric_definitions.models import FLOW_KIND, STOCK_KIND
from app.prompts.comparison_prompt import get_comparison_prompt

copomis_tools = importlib.import_module("app.tools.copomis_tools")

CATALOG = get_metric_catalog()
FLOW_METRICS = tuple(metric.name for metric in CATALOG.of_kind(FLOW_KIND))
STOCK_METRICS = tuple(metric.name for metric in CATALOG.of_kind(STOCK_KIND))
METRICS_PROCEDURE = (
    Path(__file__).resolve().parents[1] / "database/stored_procedure/sp_RefreshDailyMetrics.sql"
)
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
CAGR_ROW = {"date_ad": "2025-07-15", "metric_name": "Total Deposits", "cagr_pct": 1.43}


def run_cagr(metric_name: str) -> tuple[str, MagicMock]:
    """Runs ``get_cagr`` for one metric with a fake data service; returns its text and the fake."""
    service = MagicMock()
    service.get_cagr.return_value = [CAGR_ROW]
    with patch.object(copomis_tools, "_data_service", return_value=service):
        return copomis_tools.get_cagr.invoke({"metric_name": metric_name}, config=CONFIG), service


class CatalogLookupTests(unittest.TestCase):
    def test_a_metric_is_found_ignoring_case_and_spaces(self) -> None:
        self.assertEqual("Total Income", CATALOG.find("  total INCOME ").name)

    def test_an_unknown_metric_is_none(self) -> None:
        self.assertIsNone(CATALOG.find("Total Happiness"))

    def test_the_file_has_flow_and_stock_metrics(self) -> None:
        self.assertIn("Total Income", FLOW_METRICS)
        self.assertIn("Total Deposits", STOCK_METRICS)


class FlowCagrToolTests(unittest.TestCase):
    def test_a_flow_metric_gets_no_growth_rate_and_no_query(self) -> None:
        for name in FLOW_METRICS:
            with self.subTest(name):
                text, service = run_cagr(name.lower())
                self.assertTrue(text.startswith("NOT_APPLICABLE"))
                self.assertIn("change_yoy", text)
                service.get_cagr.assert_not_called()

    def test_a_stock_metric_is_still_queried(self) -> None:
        text, service = run_cagr("Total Deposits")

        service.get_cagr.assert_called_once()
        self.assertIn("1.43", text)

    def test_an_unknown_metric_goes_to_the_database_which_finds_nothing(self) -> None:
        _, service = run_cagr("Total Happiness")

        service.get_cagr.assert_called_once()


class ComparisonPromptTests(unittest.TestCase):
    def test_the_prompt_sends_flow_growth_to_the_year_on_year_change(self) -> None:
        prompt = get_comparison_prompt()

        self.assertIn("A FLOW metric has no CAGR", prompt)
        self.assertIn("is_fiscal_year_end", prompt)
        self.assertIn("Always name the dates that were compared", prompt)


class YearOnYearProcedureTests(unittest.TestCase):
    """The year-ago value is the same BS month and day, not an AD date a year back."""

    sql = METRICS_PROCEDURE.read_text(encoding="utf-8")

    def test_last_year_is_matched_on_the_bs_calendar(self) -> None:
        for clause in (
            "prev.year_bs = cur.year_bs - 1",
            "prev.month_bs = cur.month_bs",
            "cur.is_month_end_bs = 1",
        ):
            with self.subTest(clause):
                self.assertIn(clause, self.sql)

    def test_the_ad_date_arithmetic_is_gone(self) -> None:
        self.assertNotIn("@date_id - 10100", self.sql)
        self.assertNotIn("@date_id - 10000", self.sql)


class ChangeSignTests(unittest.TestCase):
    """A % change has the sign of the direction, also when the earlier value is negative."""

    def test_a_growing_loss_is_a_negative_change(self) -> None:
        summary_tools = importlib.import_module("app.tools.summary_tools")
        row = {"metric_name": "Net Profit", "value": -40_000_000, "chg_yoy_abs": -39_000_000}

        self.assertEqual(-3900.0, summary_tools._metric_row(row)["change_yoy_pct"])

    def test_a_shrinking_loss_and_a_normal_rise_are_positive(self) -> None:
        summary_tools = importlib.import_module("app.tools.summary_tools")

        self.assertEqual(50.0, summary_tools._change_pct(1_000_000, -2_000_000))
        self.assertEqual(10.0, summary_tools._change_pct(10, 100))
        self.assertIsNone(summary_tools._change_pct(5, 0))

    def test_the_procedure_divides_by_the_size_of_the_earlier_value(self) -> None:
        sql = METRICS_PROCEDURE.read_text(encoding="utf-8")

        for earlier in ("p1", "pm", "py"):
            with self.subTest(earlier):
                self.assertIn(f"/ ABS({earlier}.metric_value) * 100", sql)


class NoInventedDatesTests(unittest.TestCase):
    def test_every_executor_is_told_to_state_only_dates_from_the_data(self) -> None:
        self.assertIn("never give it a date", get_comparison_prompt())
        self.assertIn("Leave out the daily and monthly changes", get_comparison_prompt())


class CagrBeginningDateTests(unittest.TestCase):
    """A CAGR carries the day its beginning value comes from, so answers can name both dates."""

    def read(self, relative: str) -> str:
        return (Path(__file__).resolve().parents[1] / relative).read_text(encoding="utf-8")

    def test_the_procedure_stores_the_beginning_day(self) -> None:
        sql = self.read("database/stored_procedure/sp_RefreshCAGR.sql")

        self.assertIn("hist.date_id AS beginning_date_id", sql)

    def test_the_view_shows_it_as_a_date(self) -> None:
        sql = self.read("database/views/vw_CAGR.sql")

        self.assertIn("bd.date_ad AS beginning_date_ad", sql)
        self.assertIn("LEFT JOIN DIM_DATE bd ON c.beginning_date_id = bd.date_id", sql)

    def test_the_tool_and_the_prompt_name_it(self) -> None:
        self.assertIn("beginning_date_ad", copomis_tools.get_cagr.description)
        self.assertIn("from beginning_date_ad to date_ad", get_comparison_prompt())


if __name__ == "__main__":
    unittest.main()
