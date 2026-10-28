"""Tests that the COPOMIS data service builds queries over columns the views really have.

Covers regression of a bug where the CAGR query ordered by ``end_date``, a column ``vw_CAGR`` does
not have (its date column is ``date_ad``), which made the CAGR tool fail on every call. The test
reads the column list from the view definitions in ``database/views`` and checks that every
``ORDER BY`` column the service generates exists in the view it queries.

Production module under test: ``app.services.copomis_data_service``.

Depends on:
    - ``database/views/*.sql``: the view definitions that name the available columns.
    - ``unittest.mock``: captures the generated SQL instead of running it.

Used by:
    - pytest / ``unittest`` discovery.
"""

import pathlib
import re
import unittest
from unittest.mock import MagicMock

from app.services.copomis_data_service import CopomisDataService

VIEWS = pathlib.Path(__file__).resolve().parents[1] / "database" / "views"


def view_columns(view: str) -> set[str]:
    """Column names (or aliases) in a view's top-level SELECT list, lower-cased."""
    sql = (VIEWS / f"{view}.sql").read_text(encoding="utf-8")
    select = re.search(r"\bSELECT\b(.*?)\bFROM\b", sql, re.IGNORECASE | re.DOTALL).group(1)
    names = set()
    for item in select.split(","):
        item = re.sub(r"--.*", "", item).strip()
        if item:
            names.add(re.split(r"\s+AS\s+|\.", item, flags=re.IGNORECASE)[-1].split()[-1].lower())
    return names


def captured_sql(call) -> str:
    """The SQL a service method passes to ``_execute``."""
    service = CopomisDataService(db=MagicMock())
    service._execute = MagicMock(return_value=[])
    call(service)
    return service._execute.call_args.args[0]


class ViewColumnTests(unittest.TestCase):
    def assert_orders_by_real_columns(self, sql: str, view: str) -> None:
        order_by = re.search(r"ORDER BY (.*)$", sql).group(1)
        for column in re.findall(r"[A-Za-z_]+", re.sub(r"\b(DESC|ASC|ABS)\b", "", order_by)):
            self.assertIn(column.lower(), view_columns(view), f"{view} has no column {column}")

    def test_cagr_orders_by_a_column_the_view_has(self) -> None:
        sql = captured_sql(lambda s: s.get_cagr(metric_name="Total Deposits", branch_code=["001"]))
        self.assertIn("FROM vw_CAGR", sql)
        self.assertNotIn("end_date", sql)
        self.assert_orders_by_real_columns(sql, "vw_CAGR")

    def test_snapshot_and_trend_queries_order_by_real_columns(self) -> None:
        self.assert_orders_by_real_columns(
            captured_sql(lambda s: s.get_metric_snapshot(metric_name="Total Deposits")),
            "vw_MetricSnapshot",
        )
        self.assert_orders_by_real_columns(
            captured_sql(lambda s: s.get_balance_trend(head_code="30.1")), "vw_BalanceTrend"
        )


if __name__ == "__main__":
    unittest.main()
