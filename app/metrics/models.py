from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class TokenUsageRecord:
    """Represents a record of token usage for an LLM call."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    model_name: str = ""


@dataclass
class TelemetrySummary:
    """Represents an aggregated snapshot of performance metrics."""

    counters: Dict[str, int] = field(default_factory=dict)
    gauges: Dict[str, float] = field(default_factory=dict)
    rates: Dict[str, float] = field(default_factory=dict)
    timings: Dict[str, Dict[str, Any]] = field(default_factory=dict)
