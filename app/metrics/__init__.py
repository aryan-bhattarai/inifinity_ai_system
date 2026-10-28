"""Package for in-process performance telemetry and token budgeting.

Contains ``MetricsCollector`` (collector.py: counters, gauges and timings with a summary DTO),
the telemetry dataclasses ``TelemetrySummary``, ``TimingStats`` and ``TokenUsageRecord``
(models.py), and ``TokenBudgetService`` (token_budget.py: tiktoken-based token estimation and
budget checks). These classes hold state in memory only; nothing is persisted or sent over the
network.

Depends on:
    - ``app.metrics.collector``: ``MetricsCollector`` re-export.
    - ``app.metrics.models``: telemetry dataclasses re-export.
    - ``app.metrics.token_budget``: ``TokenBudgetService`` re-export.

Used by:
    - ``tests/test_metrics.py``: imports ``MetricsCollector`` and ``TokenBudgetService``.
    - No production importers in ``app/``.
"""

from app.metrics.collector import MetricsCollector
from app.metrics.models import TelemetrySummary, TimingStats, TokenUsageRecord
from app.metrics.token_budget import TokenBudgetService

__all__ = [
    "MetricsCollector",
    "TelemetrySummary",
    "TimingStats",
    "TokenBudgetService",
    "TokenUsageRecord",
]
