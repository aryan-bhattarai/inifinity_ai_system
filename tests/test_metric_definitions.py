"""Tests for the metric formulas file and everything built from it.

Production modules under test: ``app.metric_definitions`` (loader, resolver, sync plan),
``app.prompts.schema_context.build_supported_metrics``, the metric and balance descriptions of
``app.tools.copomis_tools`` and the report helpers of ``scripts.apply_metrics``. No database is
used: account heads and stored rows are passed in.
"""

import copy
import importlib
import unittest
from decimal import Decimal

from app.metric_definitions import MetricDefinitionError, get_metric_catalog
from app.metric_definitions.loader import parse_metric_catalog
from app.metric_definitions.resolver import AccountHead, resolve_catalog, resolve_metric
from app.metric_definitions.sync_plan import StoredMetric, build_sync_plan, metric_totals
from app.prompts.schema_context import build_supported_metrics
from app.services.copomis_data_service import _METRIC_NAME_PATTERN
from scripts import apply_metrics

copomis_tools = importlib.import_module("app.tools.copomis_tools")

HEADS = (
    AccountHead("30", False),
    AccountHead("30.1", True),
    AccountHead("30.2", True),
    AccountHead("150.8", False),
    AccountHead("150.8.1", True),
    AccountHead("160.4", True),
    AccountHead("300.1", True),
)
DOCUMENT = {
    "balance": {"group": "90", "label": "Bank Balance", "description": "Sum of the 90.* heads"},
    "metrics": [
        {"name": "Total Deposits", "kind": "stock", "description": "deposits.", "add": ["30.*"]},
        {
            "name": "Net Interest Income",
            "kind": "flow",
            "description": "interest in minus out.",
            "add": ["160.4"],
            "subtract": ["150.8.*"],
            "note": "Map all interest heads.",
        },
    ],
}


def document_with(**changes: object) -> dict:
    """A copy of ``DOCUMENT`` whose first metric has ``changes`` applied."""
    document = copy.deepcopy(DOCUMENT)
    document["metrics"][0].update(changes)
    return document


def stored(catalog, mapping) -> dict[str, StoredMetric]:
    """Stored texts equal to the catalog's, so only formula differences show."""
    return {
        metric.name: StoredMetric(metric.description, metric.calculation_rule, metric.note)
        for metric in catalog.metrics
        if metric.name in mapping
    }


class ShippedFileTest(unittest.TestCase):
    def test_the_shipped_file_loads_and_every_name_can_be_queried(self) -> None:
        catalog = get_metric_catalog()

        self.assertEqual(15, len(catalog.metrics))
        for name in catalog.names:
            with self.subTest(name=name):
                self.assertTrue(_METRIC_NAME_PATTERN.match(name))
        self.assertEqual("90", catalog.balance.group)

    def test_the_net_metrics_are_the_ones_that_subtract(self) -> None:
        nets = {m.name for m in get_metric_catalog().metrics if m.calculation_rule == "NET"}

        self.assertEqual({"Net Interest Income", "Net Profit"}, nets)


class LoaderTest(unittest.TestCase):
    def test_a_valid_document_is_parsed_in_file_order(self) -> None:
        catalog = parse_metric_catalog(DOCUMENT)

        self.assertEqual(("Total Deposits", "Net Interest Income"), catalog.names)
        self.assertEqual(("150.8.*",), catalog.metrics[1].subtract)
        self.assertEqual("SUM", catalog.metrics[0].calculation_rule)

    def test_malformed_documents_are_refused_with_the_metric_named(self) -> None:
        cases = {
            "unknown field": document_with(colour="red"),
            "bad kind": document_with(kind="daily"),
            "bad head": document_with(add=["30.x"]),
            "group without dot": document_with(add=["30*"]),
            "empty add": document_with(add=[]),
            "listed twice": document_with(add=["30.1", "30.1"]),
            "added and subtracted": document_with(add=["30.1"], subtract=["30.1"]),
            "bad name": document_with(name="Deposits; DROP"),
            "two-line text": document_with(description="a\nb"),
            "duplicate name": document_with(name="net interest income"),
        }
        for label, document in cases.items():
            with self.subTest(label), self.assertRaises(MetricDefinitionError):
                parse_metric_catalog(document)

    def test_a_missing_balance_group_is_refused(self) -> None:
        document = copy.deepcopy(DOCUMENT)
        document["balance"]["group"] = "90.*"

        with self.assertRaises(MetricDefinitionError):
            parse_metric_catalog(document)


class ResolverTest(unittest.TestCase):
    def test_a_group_takes_its_leaf_heads_only_and_signs_are_applied(self) -> None:
        resolved = resolve_catalog(parse_metric_catalog(DOCUMENT), HEADS)

        self.assertEqual({"30.1": 1, "30.2": 1}, resolved["Total Deposits"])  # not 30, not 300.1
        self.assertEqual({"160.4": 1, "150.8.1": -1}, resolved["Net Interest Income"])

    def test_typos_group_totals_and_overlaps_are_refused(self) -> None:
        cases = {
            "unknown head": ["30.9"],
            "group total": ["30"],
            "empty group": ["40.*"],
            "reached twice": ["30.*", "30.1"],
        }
        for label, add in cases.items():
            metric = parse_metric_catalog(document_with(add=add)).metrics[0]
            with self.subTest(label), self.assertRaises(MetricDefinitionError):
                resolve_metric(metric, HEADS)


class SyncPlanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = parse_metric_catalog(DOCUMENT)
        self.wanted = resolve_catalog(self.catalog, HEADS)

    def test_a_matching_database_needs_no_change(self) -> None:
        plan = build_sync_plan(
            self.catalog, self.wanted, stored(self.catalog, self.wanted), copy.deepcopy(self.wanted)
        )

        self.assertEqual((), plan.changes)

    def test_added_removed_and_flipped_heads_are_reported(self) -> None:
        current = {
            "Total Deposits": {"30.1": 1, "30.9": 1},
            "Net Interest Income": {"160.4": 1, "150.8.1": 1},
        }

        plan = build_sync_plan(self.catalog, self.wanted, stored(self.catalog, current), current)

        deposits, interest = plan.changes
        self.assertEqual((("30.2",), ("30.9",)), (deposits.added, deposits.removed))
        self.assertEqual(("150.8.1",), interest.sign_flipped)
        self.assertEqual(2, len(plan.formula_changes))

    def test_a_new_metric_is_inserted_and_a_dropped_one_is_refused(self) -> None:
        only_deposits = {"Total Deposits": self.wanted["Total Deposits"]}
        plan = build_sync_plan(
            self.catalog, self.wanted, stored(self.catalog, only_deposits), only_deposits
        )
        self.assertTrue(plan.changes[0].is_new)

        stored_extra = stored(self.catalog, self.wanted) | {
            "Old Metric": StoredMetric("x", "SUM", None)
        }
        with self.assertRaises(MetricDefinitionError):
            build_sync_plan(self.catalog, self.wanted, stored_extra, self.wanted)

    def test_a_text_only_change_does_not_count_as_a_formula_change(self) -> None:
        texts = stored(self.catalog, self.wanted)
        texts["Total Deposits"] = StoredMetric("old wording", "SUM", None)

        plan = build_sync_plan(self.catalog, self.wanted, texts, copy.deepcopy(self.wanted))

        self.assertEqual(("description",), plan.changes[0].text_changed)
        self.assertEqual((), plan.formula_changes)

    def test_totals_apply_the_signs(self) -> None:
        balances = {
            "30.1": Decimal("100"),
            "30.2": Decimal("50"),
            "160.4": Decimal("30"),
            "150.8.1": Decimal("10"),
        }

        totals = metric_totals(self.wanted, balances)

        self.assertEqual(Decimal("150"), totals["Total Deposits"])
        self.assertEqual(Decimal("20"), totals["Net Interest Income"])


class GeneratedTextTest(unittest.TestCase):
    def test_the_prompt_lists_every_metric_under_its_kind_and_the_balance_group(self) -> None:
        text = build_supported_metrics(parse_metric_catalog(DOCUMENT))

        stock, flow = text.split("FLOW metrics")
        self.assertIn("- Total Deposits: deposits.", stock)
        self.assertIn("- Net Interest Income: interest in minus out.", flow)
        self.assertIn("inside the 90.* account heads (Bank Balance)", text)

    def test_the_tools_name_every_metric_of_the_shipped_file(self) -> None:
        catalog = get_metric_catalog()

        self.assertIn(", ".join(catalog.names), copomis_tools.get_metric_snapshot.description)
        self.assertIn(catalog.balance.pattern, copomis_tools.get_total_balance.description)
        self.assertEqual(catalog.balance.group, copomis_tools.TOTAL_BALANCE_GROUP)


class ReportTest(unittest.TestCase):
    def test_long_head_lists_are_shortened(self) -> None:
        codes = tuple(f"150.{i}" for i in range(apply_metrics.MAX_LISTED_HEADS + 3))

        self.assertTrue(apply_metrics.head_list(codes).endswith("(+3 more)"))

    def test_stale_figures_are_flagged(self) -> None:
        expected = {"Total Deposits": Decimal("100.00")}

        ok = apply_metrics.stale_figure_lines({"Total Deposits": Decimal("100.004")}, expected)
        stale = apply_metrics.stale_figure_lines({"Total Deposits": Decimal("90")}, expected)

        self.assertNotIn("WARNING", ok[0])
        self.assertIn("Total Deposits", stale[0])


if __name__ == "__main__":
    unittest.main()
