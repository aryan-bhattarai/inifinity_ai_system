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
