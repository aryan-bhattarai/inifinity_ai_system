"""Package for LLM token usage and cost accounting.

Re-exports the public surface of the usage package. ``UsageCallbackHandler`` (callback.py) is a
LangChain callback that records provider-reported token counts per LLM call. The dataclasses in
models.py (``LLMCallUsage``, ``LLMCallCost``, ``TurnCost``) carry that data. pricing.py holds
``PricingTable``, ``ModelPrice`` and ``CostCalculator`` which turn usage into USD cost. factory.py
builds a ready ``CostCalculator`` from the externally configured pricing file.

Depends on:
    - ``app.usage.callback``: ``UsageCallbackHandler`` re-export.
    - ``app.usage.models``: usage and cost dataclasses re-export.
    - ``app.usage.pricing``: pricing table and cost calculator re-export.

Used by:
    - No importer uses the package-level names; callers import the submodules directly.
"""

from app.usage.callback import UsageCallbackHandler
from app.usage.models import LLMCallCost, LLMCallUsage, TurnCost
from app.usage.pricing import CostCalculator, ModelPrice, PricingTable

__all__ = [
    "CostCalculator",
    "LLMCallCost",
    "LLMCallUsage",
    "ModelPrice",
    "PricingTable",
    "TurnCost",
    "UsageCallbackHandler",
]
