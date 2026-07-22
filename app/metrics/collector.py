from contextlib import contextmanager
import time
from typing import Any, Dict, List, Optional
import psutil


class MetricsCollector:
    """Enterprise metrics collector for performance telemetry and system resource usage."""

    def __init__(self) -> None:
        self._counters: Dict[str, int] = {}
        self._gauges: Dict[str, float] = {}
        self._timings: Dict[str, List[float]] = {}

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

    def getSummary(self) -> Dict[str, Any]:
        """Generate comprehensive telemetry summary dict matching UML specification."""
        cpu_percent = psutil.cpu_percent(interval=None)
        mem_info = psutil.virtual_memory()

        # Compute cache hit rate & error rate
        hits = self._counters.get("cache_hit", 0)
        misses = self._counters.get("cache_miss", 0)
        total_cache_reqs = hits + misses
        cache_hit_rate = (hits / total_cache_reqs) if total_cache_reqs > 0 else 0.0

        total_reqs = self._counters.get("request_count", 0)
        errors = self._counters.get("error_count", 0)
        error_rate = (errors / total_reqs) if total_reqs > 0 else 0.0

        # Summarize timings (min, max, avg, P95)
        timing_stats = {}
        for name, durations in self._timings.items():
            if durations:
                sorted_d = sorted(durations)
                p95_idx = int(len(sorted_d) * 0.95)
                timing_stats[name] = {
                    "count": len(durations),
                    "min_ms": round(sorted_d[0], 2),
                    "max_ms": round(sorted_d[-1], 2),
                    "avg_ms": round(sum(durations) / len(durations), 2),
                    "p95_ms": round(sorted_d[min(p95_idx, len(sorted_d) - 1)], 2),
                }

        return {
            "counters": dict(self._counters),
            "gauges": {
                **self._gauges,
                "cpu_usage_percent": cpu_percent,
                "memory_usage_mb": round(mem_info.used / (1024 * 1024), 2),
                "memory_usage_percent": mem_info.percent,
            },
            "rates": {
                "cache_hit_rate": round(cache_hit_rate, 4),
                "error_rate": round(error_rate, 4),
            },
            "timings": timing_stats,
        }
