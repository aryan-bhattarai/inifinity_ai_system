"""Tests that the model is told what each metric means, and that tools send only needed columns."""

import importlib
import json
import unittest
from unittest.mock import MagicMock, patch

from app.prompts.balance_prompt import get_balance_prompt
from app.prompts.ratio_prompt import get_ratio_prompt
from app.prompts.schema_context import SUPPORTED_METRICS

# The metric names seeded in database/migration/1_master_etl.sql (DIM_METRIC_GROUP).
DATABASE_METRIC_NAMES = [
    "Total Deposits",
    "Total Loans",
    "Total Income",
    "Total Expenses",
    "Cash & Bank",
    "Total Investments",
    "Total Borrowings",
    "Share Capital",
    "Reserves & Funds",
    "Liquid Assets",
    "Total Liabilities",
    "Total Assets",
    "Total Equity",
    "Net Interest Income",
    "Net Profit",
]
NEPALI_DATE_COLUMNS = ("date_bs", "fiscal_year_bs", "month_name_bs")
# ``app.tools`` also exports a list called ``copomis_tools``, so load the module explicitly.
copomis_tools = importlib.import_module("app.tools.copomis_tools")


class MetricGlossaryTests(unittest.TestCase):
    def test_every_database_metric_is_defined_in_the_glossary(self) -> None:
        for name in DATABASE_METRIC_NAMES:
            self.assertIn(name, SUPPORTED_METRICS)

    def test_composite_metrics_are_explained_from_their_parts(self) -> None:
        self.assertIn("Total Equity: share capital + reserves & funds", SUPPORTED_METRICS)
        self.assertIn("Net Profit: Total Income minus Total Expenses", SUPPORTED_METRICS)

    def test_stock_and_flow_metrics_are_told_apart(self) -> None:
        self.assertIn("STOCK metrics", SUPPORTED_METRICS)
        self.assertIn("FLOW metrics", SUPPORTED_METRICS)

    def test_the_model_is_told_not_to_fetch_unrequested_metrics(self) -> None:
        self.assertIn("fetch only the metrics the user named", SUPPORTED_METRICS)
        self.assertIn("ONE call to `get_metric_totals` listing EVERY metric", get_balance_prompt())

    def test_the_balance_prompt_contains_the_glossary(self) -> None:
        self.assertIn("Total Assets: cash + bank + investments", get_balance_prompt())


class RatioPromptTests(unittest.TestCase):
    def test_cd_ratio_is_mapped_to_its_column(self) -> None:
        prompt = get_ratio_prompt()
        self.assertIn("loan_to_deposit (this is the CD ratio", prompt)

    def test_npl_is_not_offered(self) -> None:
        prompt = get_ratio_prompt()
        self.assertIn("NOT AVAILABLE (say so if asked): NPL", prompt)


class ToolColumnTests(unittest.TestCase):
    def test_column_lists_leave_out_the_nepali_date_columns(self) -> None:
        for columns in (copomis_tools.SNAPSHOT_COLUMNS, copomis_tools.TREND_COLUMNS):
            for unwanted in NEPALI_DATE_COLUMNS:
                self.assertNotIn(unwanted, columns)

    def test_the_snapshot_tool_asks_for_the_short_column_list(self) -> None:
        service = MagicMock()
        service.get_metric_snapshot.return_value = [{"metric_value": 1}]
        with patch.object(copomis_tools, "_scoped_service", return_value=(service, None)):
            result = copomis_tools.get_metric_snapshot.invoke({"metric_name": "Total Deposits"})
        self.assertEqual(json.loads(result), [{"metric_value": 1}])
        self.assertEqual(
            service.get_metric_snapshot.call_args.kwargs["columns"], copomis_tools.SNAPSHOT_COLUMNS
        )

    def test_the_trend_tool_asks_for_the_short_column_list(self) -> None:
        service = MagicMock()
        service.get_balance_trend.return_value = [{"bal_current": 1}]
        with patch.object(copomis_tools, "_scoped_service", return_value=(service, None)):
            copomis_tools.get_balance_trend.invoke({"head_code": "30.1"})
        self.assertEqual(
            service.get_balance_trend.call_args.kwargs["columns"], copomis_tools.TREND_COLUMNS
        )


if __name__ == "__main__":
    unittest.main()
