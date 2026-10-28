"""Model price lookup and per-turn USD cost calculation.

``PricingTable`` loads prices (USD per one million tokens) from an external JSON file, so prices
are configuration, not code. ``CostCalculator`` prices each ``LLMCallUsage`` and sums them into a
``TurnCost`` quantized to 8 decimal places (matches DECIMAL(18,8) in the database). Models with
no configured price are logged and recorded at cost 0 with ``priced=False`` rather than failing
the request. A pricing file that cannot be read yields an empty table (all costs 0) and an error
log. Calculation uses ``Decimal`` throughout.

Depends on:
    - ``app.logger.base``: ``Logger`` interface.
    - ``app.logger.console``: default ``ConsoleLogger``.
    - ``app.usage.models``: ``LLMCallUsage``, ``LLMCallCost``, ``TurnCost``.

Used by:
    - ``app.usage.factory``: builds a calculator from the configured file.
    - ``app.agent.graph``, ``app.agent.nodes.persist_conversation_node``: type and use the
      calculator.
    - ``tests/test_usage_and_cost.py``, ``tests/test_conversation_log.py``: use it with in-memory
      tables.

Notes:
    - Expected JSON shape: ``{"version": "...", "models": {"<model>": {"input_per_million": 0.15,
      "output_per_million": 0.6}}}``.
    - Model lookup order: exact name, name without ``provider/`` prefix, longest key prefix.
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Iterable

from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.usage.models import LLMCallCost, LLMCallUsage, TurnCost

TOKENS_PER_MILLION = Decimal(1_000_000)
COST_PRECISION = Decimal("0.00000001")  # matches DECIMAL(18,8) in the DB
UNVERSIONED = "unversioned"


@dataclass(frozen=True)
class ModelPrice:
    """USD price per one million tokens."""

    input_per_million: Decimal
    output_per_million: Decimal


class PricingTable:
    """Model price lookup loaded from an external JSON file.

    Expected shape:
    {"version": "...", "models": {"<model>": {"input_per_million": 0.15, "output_per_million": 0.6}}}
    """

    def __init__(self, prices: dict[str, ModelPrice], version: str = UNVERSIONED) -> None:
        """Hold ``prices`` keyed by model name and tag them with a pricing ``version``."""
        self._prices = prices
        self.version = version

    @classmethod
    def from_file(cls, path: Path, logger: Logger | None = None) -> "PricingTable":
        """Load a table from a JSON file.

        On any read or parse error, log it and return an empty table
        (so every cost is recorded as 0) instead of raising.
        """
        logger = logger or ConsoleLogger("PRICING_TABLE")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            prices = {
                name: ModelPrice(
                    input_per_million=Decimal(str(entry["input_per_million"])),
                    output_per_million=Decimal(str(entry["output_per_million"])),
                )
                for name, entry in raw.get("models", {}).items()
            }
            return cls(prices, str(raw.get("version", UNVERSIONED)))
        except (OSError, ValueError, KeyError, ArithmeticError) as exc:
            logger.error(
                "Could not load model pricing; costs will be recorded as 0",
                metadata={"path": str(path), "error": str(exc)},
            )
            return cls({})

    def lookup(self, model: str) -> ModelPrice | None:
        """Exact match first, then without a 'provider/' prefix, then longest key prefix."""
        candidates = [model, model.rsplit("/", 1)[-1]]
        for candidate in candidates:
            if candidate in self._prices:
                return self._prices[candidate]
        bare = candidates[-1]
        matches = [name for name in self._prices if bare.startswith(name)]
        return self._prices[max(matches, key=len)] if matches else None


class CostCalculator:
    """Computes the USD cost of a whole turn as the sum of its LLM calls."""

    def __init__(self, pricing: PricingTable, logger: Logger | None = None) -> None:
        self._pricing = pricing
        self._logger = logger or ConsoleLogger("COST_CALCULATOR")

    def calculate(self, usages: Iterable[LLMCallUsage]) -> TurnCost:
        """Price each usage and aggregate into a ``TurnCost``.

        Unpriced models contribute 0 USD and are flagged ``priced=False`` on their call.
        """
        priced_calls = tuple(self._price_call(usage) for usage in usages)
        total = sum((call.cost_usd for call in priced_calls), Decimal(0))
        return TurnCost(
            calls=priced_calls,
            input_tokens=sum(call.usage.input_tokens for call in priced_calls),
            output_tokens=sum(call.usage.output_tokens for call in priced_calls),
            total_cost_usd=total.quantize(COST_PRECISION),
            pricing_version=self._pricing.version,
        )

    def _price_call(self, usage: LLMCallUsage) -> LLMCallCost:
        price = self._pricing.lookup(usage.model)
        if price is None:
            self._logger.warning(
                "No pricing configured for model; cost recorded as 0",
                metadata={"model": usage.model},
            )
            return LLMCallCost(usage, Decimal(0), priced=False)
        cost = (
            usage.input_tokens * price.input_per_million
            + usage.output_tokens * price.output_per_million
        ) / TOKENS_PER_MILLION
        return LLMCallCost(usage, cost, priced=True)
