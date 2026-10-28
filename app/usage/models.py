"""Immutable data carriers for LLM token usage and cost.

Defines ``LLMCallUsage`` (tokens reported by the provider for one call), ``LLMCallCost`` (that
usage plus its USD cost and whether a price was found) and ``TurnCost`` (aggregate for a whole
conversation turn, including the pricing version used). All are frozen dataclasses with no
behaviour beyond simple derived totals. Costs use ``Decimal`` to avoid float drift.

Depends on:
    - No project modules (stdlib ``dataclasses`` and ``decimal`` only).

Used by:
    - ``app.usage.callback``: builds ``LLMCallUsage`` records.
    - ``app.usage.pricing``: builds ``LLMCallCost`` and ``TurnCost``.
    - ``app.models.conversation_turn``: references ``LLMCallCost`` in the turn record.
    - ``tests/test_usage_and_cost.py``, ``tests/test_conversation_log.py``: build usages.

Notes:
    - ``UNKNOWN_MODEL_NAME`` is the sentinel used when the provider reports no model name.
"""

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
        """Input plus output tokens for this call."""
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
        """Input plus output tokens across all calls in the turn."""
        return self.input_tokens + self.output_tokens

    @property
    def models_used(self) -> tuple[str, ...]:
        """Distinct model names used in the turn, in first-use order."""
        seen: dict[str, None] = {}
        for call in self.calls:
            seen.setdefault(call.usage.model, None)
        return tuple(seen)
