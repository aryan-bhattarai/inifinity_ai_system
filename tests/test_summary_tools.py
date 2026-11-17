"""Tests for the database-computed summaries and the tools that return them.

Production modules under test: the summary methods of ``CopomisDataService`` (SQL shape and bound
values, captured without a database) and ``app.tools.summary_tools`` (answers built from a fake
service, branch scoping, input errors).
"""

import importlib
import json
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

from app.services.copomis_data_service import RATIO_FORMULAS, CopomisDataService

summary_tools = importlib.import_module("app.tools.summary_tools")
D = Decimal


def captured(call) -> tuple[str, dict]:
    """The SQL and bound values a service method passes to ``_execute``."""
    service = CopomisDataService(db=MagicMock())
    service._execute = MagicMock(return_value=[])
    call(service)
    sql, params = service._execute.call_args.args
    return sql, params


def config_for(branches: list[str], all_branches: bool) -> dict:
    """A tool config with a user context like the one built from the token."""
    context = {
        "user_id": "u1",
        "full_name": "User",
        "allowed_branches": branches,
        "all_branches": all_branches,
        "client_id": "demo",
    }
    return {"configurable": {"user_context": context}}


ALL = config_for([], True)


def run(tool, args: dict, service: MagicMock, config: dict = ALL) -> dict | str:
    """Runs a tool against a fake service through the real branch scoping."""
    with patch("app.tools.copomis_tools._data_service", return_value=service):
        text = tool.invoke(args, config=config)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


class SummaryQueryTests(unittest.TestCase):
    def test_metric_totals_sum_in_sql_with_bound_names(self) -> None:
        sql, params = captured(lambda s: s.get_metric_totals(["Total Deposits", "Total Loans"]))
        self.assertIn("SUM(metric_value)", sql)
        self.assertIn("metric_name IN (:metric_0,:metric_1)", sql)
        self.assertNotIn("Total Deposits", sql)
        self.assertEqual(params["metric_1"], "Total Loans")
        self.assertIn("SELECT MAX(date_ad) FROM vw_MetricSnapshot", sql)

    def test_metric_totals_by_branch_groups_per_branch(self) -> None:
        sql, _ = captured(lambda s: s.get_metric_totals(["Total Deposits"], by_branch=True))
        self.assertIn("GROUP BY date_ad, metric_name, branch_code", sql)

    def test_series_period_comes_from_a_fixed_list(self) -> None:
        sql, _ = captured(lambda s: s.get_metric_series("Total Deposits", "bs_month"))
        self.assertIn("d.month_bs", sql)
        with self.assertRaises(ValueError):
            CopomisDataService(db=MagicMock()).get_metric_series("Total Deposits", "1; DROP")

    def test_breakdown_uses_leaf_heads_only(self) -> None:
        sql, params = captured(lambda s: s.get_head_breakdown("30", branch_code=["001"]))
        self.assertIn("ah.is_leaf = 1", sql)
        self.assertIn("bt.branch_code IN (:branch_code_0)", sql)
        self.assertEqual(params["head_pattern"], "30.%")

    def test_reconciliation_compares_groups_with_their_sub_heads(self) -> None:
        sql, _ = captured(lambda s: s.check_reconciliation(group_code="90", branch_code="001"))
        self.assertIn("c.parent_id = p.account_head_id", sql)
        self.assertIn("pb.branch_code = :branch_code", sql)

    def test_bad_inputs_are_rejected_before_any_query(self) -> None:
        service = CopomisDataService(db=MagicMock())
        service._execute = MagicMock()
        bad_calls = [
            lambda: service.get_metric_totals(["Total'; DROP"]),
            lambda: service.get_largest_daily_changes("Total Deposits", direction="sideways"),
            lambda: service.get_head_breakdown("30%"),
            lambda: service.get_anomaly_summary(anomaly_type="EVERYTHING"),
            lambda: service.get_account_head_info(name_contains="x%' OR 1=1"),
        ]
        for call in bad_calls:
            with self.assertRaises(ValueError):
                call()
        service._execute.assert_not_called()


class MetricTotalsToolTests(unittest.TestCase):
    def test_percentages_come_from_the_summed_values(self) -> None:
        service = MagicMock()
        service.get_metric_totals.return_value = [
            {
                "date_ad": "2025-07-15",
                "metric_name": "Total Deposits",
                "value": D("110"),
                "chg_day_abs": D("10"),
                "chg_month_abs": None,
                "chg_yoy_abs": None,
                "chg_fytd_abs": None,
            }
        ]
        result = run(summary_tools.get_metric_totals, {"metric_names": ["Total Deposits"]}, service)
        row = result["rows"][0]
        self.assertEqual(
            (row["value"], row["change_day"], row["change_day_pct"]), (110.0, 10.0, 10.0)
        )
        self.assertNotIn("change_month", row)

    def test_metrics_that_do_not_exist_are_reported(self) -> None:
        service = MagicMock()
        service.get_metric_totals.return_value = [
            {"date_ad": "d", "metric_name": "Total Deposits", "value": D("1")}
        ]
        result = run(
            summary_tools.get_metric_totals,
            {"metric_names": ["Total Deposits", "Total Balance"]},
            service,
        )
        self.assertEqual(result["not_found"], ["Total Balance"])

    def test_branch_users_are_limited_to_their_branches(self) -> None:
        service = MagicMock()
        service.get_metric_totals.return_value = []
        run(
            summary_tools.get_metric_totals,
            {"metric_names": ["Total Deposits"]},
            service,
            config_for(["001"], False),
        )
        self.assertEqual(service.get_metric_totals.call_args.args[2], ["001"])

    def test_another_branch_is_refused(self) -> None:
        service = MagicMock()
        result = run(
            summary_tools.get_metric_totals,
            {"metric_names": ["Total Deposits"], "branch_code": "002"},
            service,
            config_for(["001"], False),
        )
        self.assertIn("ACCESS_DENIED", result["error"])
        service.get_metric_totals.assert_not_called()


class RatioToolTests(unittest.TestCase):
    def totals(self, loans: str, deposits: str, branch: str | None = None) -> list[dict]:
        rows = [
            {"date_ad": "d", "metric_name": "Total Loans", "value": D(loans)},
            {"date_ad": "d", "metric_name": "Total Deposits", "value": D(deposits)},
        ]
        for row in rows:
            if branch:
                row["branch_code"] = branch
        return rows

    def test_overall_ratio_is_the_ratio_of_sums_not_an_average(self) -> None:
        # Branch 001: 90/100 = 90 %, branch 002: 10/300 = 3.33 %. Averaging gives 46.7 %; the
        # true ratio is total loans / total deposits = 100/400 = 25 %.
        service = MagicMock()
        service.get_metric_totals.return_value = self.totals("100", "400")
        result = run(summary_tools.get_ratios, {"ratio_names": ["loan_to_deposit"]}, service)
        self.assertEqual(result["ratios"][0]["value_pct"], 25.0)

    def test_per_branch_ratios(self) -> None:
        service = MagicMock()
        service.get_metric_totals.side_effect = [
            self.totals("100", "400"),
            self.totals("90", "100", "001") + self.totals("10", "300", "002"),
        ]
        result = run(
            summary_tools.get_ratios,
            {"ratio_names": ["loan_to_deposit"], "by_branch": True},
            service,
        )
        values = {r["branch_code"]: r["value_pct"] for r in result["by_branch"]}
        self.assertEqual(values, {"001": 90.0, "002": 3.33})

    def test_ratios_without_data_or_unknown_are_explained(self) -> None:
        service = MagicMock()
        for name in ("staff_expense_ratio", "npl"):
            result = run(summary_tools.get_ratios, {"ratio_names": [name]}, service)
            self.assertIn("INVALID_INPUT", result["error"])
        service.get_metric_totals.assert_not_called()

    def test_every_formula_uses_real_metric_names(self) -> None:
        from app.prompts.schema_context import SUPPORTED_METRICS

        for numerator, denominator in RATIO_FORMULAS.values():
            self.assertIn(numerator, SUPPORTED_METRICS)
            self.assertIn(denominator, SUPPORTED_METRICS)


class OtherToolTests(unittest.TestCase):
    def test_series_has_changes_and_a_summary(self) -> None:
        service = MagicMock()
        service.get_metric_series.return_value = [
            {"period": "2025-05", "period_end": "2025-05-31", "value": D("100")},
            {"period": "2025-06", "period_end": "2025-06-30", "value": D("120")},
            {"period": "2025-07", "period_end": "2025-07-15", "value": D("90")},
        ]
        result = run(summary_tools.get_metric_series, {"metric_name": "Total Deposits"}, service)
        self.assertEqual(result["points"][1]["change_pct"], 20.0)
        self.assertEqual(result["summary"]["total_change_pct"], -10.0)
        self.assertEqual((result["summary"]["highest"], result["summary"]["lowest"]), (120.0, 90.0))

    def test_breakdown_gives_shares_and_groups_the_rest(self) -> None:
        service = MagicMock()
        service.get_head_breakdown.return_value = [
            {"date_ad": "d", "head_code": "30.3", "head_name_clean": "A", "balance": D("60")},
            {"date_ad": "d", "head_code": "30.1", "head_name_clean": "B", "balance": D("30")},
            {"date_ad": "d", "head_code": "30.4", "head_name_clean": "C", "balance": D("10")},
        ]
        result = run(summary_tools.get_head_breakdown, {"group_code": "30", "top_n": 2}, service)
        self.assertEqual(result["group_total"], 100.0)
        self.assertEqual([h["share_pct"] for h in result["heads"]], [60.0, 30.0])
        self.assertEqual((result["other_heads"], result["other_total"]), (1, 10.0))

    def test_reconciliation_lists_only_mismatches(self) -> None:
        service = MagicMock()
        service.check_reconciliation.return_value = [
            {
                "date_ad": "d",
                "branch_code": "001",
                "head_name_clean": "90 Bank",
                "group_balance": D("50"),
                "sub_heads_total": D("50"),
            },
            {
                "date_ad": "d",
                "branch_code": "001",
                "head_name_clean": "10 Share Capital",
                "group_balance": D("0"),
                "sub_heads_total": D("16"),
            },
        ]
        result = run(summary_tools.check_reconciliation, {}, service)
        self.assertEqual((result["groups_checked"], result["mismatched"]), (2, 1))
        self.assertEqual(result["mismatches"][0]["difference"], -16.0)

    def test_account_balance_finds_heads_by_name_in_one_call(self) -> None:
        service = MagicMock()
        service.get_account_balances.return_value = [
            {
                "date_ad": "d",
                "head_code": "30.4",
                "head_name_clean": "30.4 CHILD SAVING",
                "is_leaf": True,
                "financial_subcategory": "Deposits",
                "balance": D("6647866.55"),
            }
        ]
        result = run(summary_tools.get_account_balance, {"name_contains": "child saving"}, service)
        self.assertEqual(result["heads"][0]["balance"], 6647866.55)
        self.assertNotIn("is_group", result["heads"][0])
        self.assertEqual(result["total"], 6647866.55)

    def test_account_balance_total_does_not_count_a_group_and_its_sub_heads_twice(self) -> None:
        def head(code: str, leaf: bool, balance: str) -> dict:
            return {
                "date_ad": "d",
                "head_code": code,
                "head_name_clean": code,
                "is_leaf": leaf,
                "financial_subcategory": None,
                "balance": D(balance),
            }

        service = MagicMock()
        service.get_account_balances.return_value = [
            head("30", False, "100.00"),
            head("30.1", True, "60.00"),
            head("30.2", True, "40.00"),
            head("300.1", True, "5.00"),
        ]
        result = run(summary_tools.get_account_balance, {"name_contains": "saving"}, service)
        self.assertEqual(result["total"], 105.0)
        parents = {h["head_code"]: h.get("part_of") for h in result["heads"]}
        self.assertEqual(parents, {"30": None, "30.1": "30", "30.2": "30", "300.1": None})

    def test_account_balance_query_is_bound_and_needs_a_name_or_code(self) -> None:
        sql, params = captured(lambda s: s.get_account_balances(name_contains="child"))
        self.assertIn("bt.head_name_clean LIKE :name_pattern", sql)
        self.assertEqual(params["name_pattern"], "%child%")
        with self.assertRaises(ValueError):
            CopomisDataService(db=MagicMock()).get_account_balances()

    def test_no_user_context_means_no_query(self) -> None:
        service = MagicMock()
        with patch("app.tools.copomis_tools._data_service", return_value=service):
            text = summary_tools.get_head_breakdown.invoke({"group_code": "30"}, config={})
        self.assertIn("ACCESS_DENIED", text)
        service.get_head_breakdown.assert_not_called()


class ExecutorToolSetTests(unittest.TestCase):
    """Each executor can answer its field with summary tools, and no longer needs raw snapshots."""

    EXPECTED = {
        "balance_executor_node": {
            "get_total_balance",
            "get_metric_totals",
            "get_head_breakdown",
            "get_account_balance",
        },
        "trend_executor_node": {"get_metric_series", "get_largest_changes", "get_ratio_series"},
        "comparison_executor_node": {"get_metric_totals", "get_ratios", "get_metric_series"},
        "ratio_executor_node": {"get_ratios", "get_ratio_series"},
        "anomaly_executor_node": {"get_anomaly_summary", "get_largest_changes"},
        "validation_executor_node": {"check_reconciliation", "check_data_coverage"},
        "report_orchestrator_node": {"get_metric_totals", "get_ratios"},
    }

    def bound_tools(self, node: str) -> set[str]:
        module = importlib.import_module(f"app.agent.nodes.{node}")
        prepare = next(getattr(module, n) for n in dir(module) if n.startswith("_prepare_"))
        with patch("app.agent.executor_call.LLMService") as llm:
            prepare({"messages": [], "user_context": None})
        return {t.name for t in llm.return_value.bind_tools.call_args.args[0]}

    def test_each_executor_has_the_tools_of_its_field(self) -> None:
        for node, needed in self.EXPECTED.items():
            with self.subTest(node=node):
                tools = self.bound_tools(node)
                self.assertTrue(needed <= tools, needed - tools)
                self.assertNotIn("get_metric_snapshot", tools)

    def test_every_bound_tool_can_be_executed(self) -> None:
        registered = {t.name for t in importlib.import_module("app.tools").all_tools}
        for node in self.EXPECTED:
            with self.subTest(node=node):
                self.assertTrue(self.bound_tools(node) <= registered)


if __name__ == "__main__":
    unittest.main()
