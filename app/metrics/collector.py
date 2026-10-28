"""In-memory metrics collector for counters, gauges, timings and host resource usage.

``MetricsCollector`` accumulates named counters (``increment``), gauges (``record``) and timing
samples in milliseconds (``timing`` or the ``measure_timing`` context manager). ``getSummary``
builds a ``TelemetrySummary`` snapshot that adds CPU and memory gauges from ``psutil``, derived
rates (``cache_hit_rate`` from ``cache_hit``/``cache_miss``, ``error_rate`` from
``error_count``/``request_count``) and per-timing min, max, average and P95. Rates are 0.0 when
the denominator is 0.

Depends on:
    - ``app.metrics.models``: ``TelemetrySummary`` and ``TimingStats``.
    - ``psutil``: system CPU and memory readings.

Used by:
    - ``tests/test_metrics.py``: unit tests.
    - No production importers in ``app/``.

Notes:
    - State is plain dicts with no locking; it is not safe for concurrent writers.
    - Metric names are caller-defined; never put user data or identifiers in them.
"""

import time
from contextlib import contextmanager
from typing import Any

import psutil

from app.metrics.models import TelemetrySummary, TimingStats


class MetricsCollector:
    """Enterprise metrics collector for performance telemetry and system resource usage."""

    def __init__(self) -> None:
        self._counters: dict[str, int] = {}
        self._gauges: dict[str, float] = {}
        self._timings: dict[str, list[float]] = {}

    def record(self, name: str, value: float) -> None:
        """Record a gauge value (e.g. memory_usage_mb, cpu_percent, queue_length)."""
        self._gauges[name] = float(value)

    def increment(self, counter: str, amount: int = 1) -> None:
        """Increment a counter metric (e.g. request_count, cache_hit, error_count)."""
        self._counters[counter] = self._counters.get(counter, 0) + amount

    def timing(self, name: str, duration_ms: float) -> None:
        """Record execution duration in milliseconds."""
        if name not in self._timings:
            self._timings[name] = []
        self._timings[name].append(float(duration_ms))

    @contextmanager
    def measure_timing(self, name: str):
        """Context manager helper to measure code block execution duration."""
        start_time = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            self.timing(name, elapsed_ms)

    def getSummary(self) -> TelemetrySummary:
        """Generate comprehensive telemetry summary DTO matching UML specification."""
        return TelemetrySummary(
            counters=dict(self._counters),
            gauges=self._compute_system_gauges(),
            rates=self._compute_rates(),
            timings=self._compute_timing_stats(),
        )

    # Private Helper Methods
    def _compute_system_gauges(self) -> dict[str, float]:
        """Fetch system CPU and RAM metrics via psutil combined with recorded gauges."""
        cpu_percent = psutil.cpu_percent(interval=None)
        mem_info = psutil.virtual_memory()

        system_gauges = {
            **self._gauges,
            "cpu_usage_percent": float(cpu_percent),
            "memory_usage_mb": round(mem_info.used / (1024 * 1024), 2),
            "memory_usage_percent": float(mem_info.percent),
        }
        return system_gauges

    def _compute_rates(self) -> dict[str, float]:
        """Calculate cache hit rates and request error rates."""
        hits = self._counters.get("cache_hit", 0)
        misses = self._counters.get("cache_miss", 0)
        total_cache_reqs = hits + misses
        cache_hit_rate = (hits / total_cache_reqs) if total_cache_reqs > 0 else 0.0

        total_reqs = self._counters.get("request_count", 0)
        errors = self._counters.get("error_count", 0)
        error_rate = (errors / total_reqs) if total_reqs > 0 else 0.0

        return {
            "cache_hit_rate": round(cache_hit_rate, 4),
            "error_rate": round(error_rate, 4),
        }

    def _compute_timing_stats(self) -> dict[str, dict[str, Any]]:
        """Calculate statistical distributions (min, max, avg, P95) for timing metrics."""
        timing_stats: dict[str, dict[str, Any]] = {}
        for name, durations in self._timings.items():
            if not durations:
                continue
            sorted_d = sorted(durations)
            p95_idx = int(len(sorted_d) * 0.95)
            p95_val = sorted_d[min(p95_idx, len(sorted_d) - 1)]

            stats = TimingStats(
                count=len(durations),
                min_ms=round(sorted_d[0], 2),
                max_ms=round(sorted_d[-1], 2),
                avg_ms=round(sum(durations) / len(durations), 2),
                p95_ms=round(p95_val, 2),
            )
            timing_stats[name] = {
                "count": stats.count,
                "min_ms": stats.min_ms,
                "max_ms": stats.max_ms,
                "avg_ms": stats.avg_ms,
                "p95_ms": stats.p95_ms,
            }
        return timing_stats
