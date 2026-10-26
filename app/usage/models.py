from dataclasses import dataclass
from decimal import Decimal

UNKNOWN_MODEL_NAME = "unknown"


@dataclass(frozen=True)
class LLMCallUsage:
    """Token usage reported by the provider for a single LLM call."""

    model: str
    input_tokens: int
    output_tokens: int
    usage_reported: bool = True

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class LLMCallCost:
    """Usage of a single LLM call together with its computed USD cost."""

    usage: LLMCallUsage
    cost_usd: Decimal
    priced: bool


@dataclass(frozen=True)
class TurnCost:
    """Aggregated token usage and cost for one full conversation turn."""

    calls: tuple[LLMCallCost, ...]
    input_tokens: int
    output_tokens: int
    total_cost_usd: Decimal
    pricing_version: str

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def models_used(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for call in self.calls:
            seen.setdefault(call.usage.model, None)
        return tuple(seen)
