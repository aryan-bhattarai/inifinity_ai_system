"""Tests for the in-process metrics collector and the token budget service.

Covers ``MetricsCollector`` (gauges, counters and derived rates, timing statistics and the
``measure_timing`` context, presence of system metrics) and ``TokenBudgetService`` (token
estimation, accumulating usage totals, budget limit checks, LangSmith metadata).

Production modules under test: ``app.metrics.collector`` and ``app.metrics.token_budget``.

Depends on:
    - ``app.metrics``: ``MetricsCollector``, ``TokenBudgetService``.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - Pure in-process tests; nothing external is used.
"""

import time
import unittest

from app.metrics import MetricsCollector, TokenBudgetService


class TestMetricsCollector(unittest.TestCase):
    """Test suite for MetricsCollector class."""

    def setUp(self) -> None:
        self.collector = MetricsCollector()

    def test_record_gauges(self) -> None:
        self.collector.record("queue_length", 12)
        summary = self.collector.getSummary()
        self.assertEqual(summary["gauges"]["queue_length"], 12.0)

    def test_increment_counters_and_calculate_rates(self) -> None:
        self.collector.increment("request_count", 10)
        self.collector.increment("cache_hit", 8)
        self.collector.increment("cache_miss", 2)
        self.collector.increment("error_count", 1)

        summary = self.collector.getSummary()
        self.assertEqual(summary["counters"]["request_count"], 10)
        self.assertEqual(summary["counters"]["cache_hit"], 8)
        self.assertEqual(summary["counters"]["cache_miss"], 2)
        self.assertEqual(summary["counters"]["error_count"], 1)

        # Check calculated rates
        self.assertEqual(summary["rates"]["cache_hit_rate"], 0.8)
        self.assertEqual(summary["rates"]["error_rate"], 0.1)

    def test_timing_and_measure_timing(self) -> None:
        self.collector.timing("api_latency", 100.0)
        self.collector.timing("api_latency", 200.0)
        self.collector.timing("api_latency", 300.0)

        with self.collector.measure_timing("sql_execution_time"):
            time.sleep(0.01)

        summary = self.collector.getSummary()
        self.assertIn("api_latency", summary["timings"])
        self.assertEqual(summary["timings"]["api_latency"]["count"], 3)
        self.assertEqual(summary["timings"]["api_latency"]["min_ms"], 100.0)
        self.assertEqual(summary["timings"]["api_latency"]["max_ms"], 300.0)
        self.assertEqual(summary["timings"]["api_latency"]["avg_ms"], 200.0)

        self.assertIn("sql_execution_time", summary["timings"])
        self.assertGreater(summary["timings"]["sql_execution_time"]["min_ms"], 0.0)

    def test_system_metrics_presence(self) -> None:
        summary = self.collector.getSummary()
        self.assertIn("cpu_usage_percent", summary["gauges"])
        self.assertIn("memory_usage_mb", summary["gauges"])
        self.assertIn("memory_usage_percent", summary["gauges"])


class TestTokenBudgetService(unittest.TestCase):
    """Test suite for TokenBudgetService class."""

    def setUp(self) -> None:
        self.service = TokenBudgetService(max_token_budget=100)

    def test_estimate_tokens(self) -> None:
        text = "The quick brown fox jumps over the lazy dog"
        count = self.service.estimate_tokens(text)
        self.assertGreater(count, 0)
        self.assertEqual(self.service.estimate_tokens(""), 0)

    def test_track_usage_accumulates_totals(self) -> None:
        usage1 = self.service.track_usage(
            input_text="What is Q3 revenue?",
            output_text="Revenue was $4.2M.",
        )
        self.assertGreater(usage1["input_tokens"], 0)
        self.assertGreater(usage1["output_tokens"], 0)
        self.assertEqual(
            usage1["total_tokens"],
            usage1["input_tokens"] + usage1["output_tokens"],
        )

        initial_total = self.service.total_tokens

        usage2 = self.service.track_usage(
            input_text="Show top customers",
            output_text="Top customer is Corp A.",
        )
        self.assertEqual(self.service.total_tokens, initial_total + usage2["total_tokens"])

    def test_check_budget_limits(self) -> None:
        self.assertTrue(self.service.check_budget(10))
        # Exceed max budget of 100
        self.assertFalse(self.service.check_budget(150))

    def test_get_langsmith_metadata(self) -> None:
        meta = self.service.get_langsmith_metadata(
            input_text="Select * from transactions",
            output_text="Executed successfully",
            model_name="llama-3.3-70b",
        )
        self.assertEqual(meta["ls_provider"], "langgraph")
        self.assertEqual(meta["ls_model_name"], "llama-3.3-70b")
        self.assertIn("token_usage", meta)
        self.assertIn("cumulative_total_tokens", meta)


if __name__ == "__main__":
    unittest.main()
