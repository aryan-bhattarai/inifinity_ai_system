"""Factory that builds the ``CostCalculator`` from the externally configured pricing file.

Keeps pricing configuration out of business logic: the path comes from the ``MODEL_PRICING_FILE``
setting and is resolved against the project root when relative. A missing or unreadable file does
not raise; ``PricingTable.from_file`` logs the error and yields an empty table so costs are
recorded as 0.

Depends on:
    - ``app.config``: ``get_settings`` for ``MODEL_PRICING_FILE``.
    - ``app.usage.pricing``: ``CostCalculator`` and ``PricingTable``.

Used by:
    - ``app.agent.graph``: builds the calculator injected into the persistence node.
"""

from pathlib import Path

from app.config import get_settings
from app.usage.pricing import CostCalculator, PricingTable

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def create_cost_calculator() -> CostCalculator:
    """Builds a CostCalculator from the externally configured pricing file."""
    pricing_path = Path(get_settings().MODEL_PRICING_FILE)
    if not pricing_path.is_absolute():
        pricing_path = PROJECT_ROOT / pricing_path
    return CostCalculator(PricingTable.from_file(pricing_path))
