"""Data transfer objects for telemetry and token usage records.

``TimingStats`` is a frozen summary (count, min, max, average, P95 in ms) of one timing metric.
``TokenUsageRecord`` is a frozen record of input, output and total tokens plus model name for an
LLM call. ``TelemetrySummary`` is the snapshot returned by ``MetricsCollector.getSummary``; it
also supports dict-style access (``summary["counters"]``, ``"gauges" in summary``) for backward
compatibility and ``to_dict``.

Depends on:
    - No project modules (stdlib ``dataclasses`` and ``typing`` only).

Used by:
    - ``app.metrics.collector``: builds ``TelemetrySummary`` and ``TimingStats``.
    - ``app.metrics``: re-exports all three classes.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TimingStats:
    """Statistical summary for a recorded timing metric."""

    count: int
    min_ms: float
    max_ms: float
    avg_ms: float
    p95_ms: float


@dataclass(frozen=True)
class TokenUsageRecord:
    """Represents a record of token usage for an LLM call."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    model_name: str = ""


@dataclass
class TelemetrySummary:
    """Strongly-typed snapshot of performance telemetry and system metrics."""

    counters: dict[str, int] = field(default_factory=dict)
    gauges: dict[str, float] = field(default_factory=dict)
    rates: dict[str, float] = field(default_factory=dict)
    timings: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        """Enables dictionary-like subscripting for backward compatibility (e.g. summary['counters'])."""
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(f"Invalid key '{key}' for TelemetrySummary")

    def __contains__(self, key: str) -> bool:
        """Enables 'key in summary' checks."""
        return hasattr(self, key)

    def to_dict(self) -> dict[str, Any]:
        """Convert TelemetrySummary object to a standard Python dictionary."""
        return {
            "counters": self.counters,
            "gauges": self.gauges,
            "rates": self.rates,
            "timings": self.timings,
        }
