"""Package for the metric formulas: which account heads make up each metric.

The formulas live in ``config/metrics.yaml`` (the only place to edit them). ``loader`` reads and
validates that file into the value objects of ``models``; ``resolver`` expands head patterns
such as ``30.*`` into the leaf heads stored in ``MAP_METRIC_ACCOUNT`` by ``scripts.apply_metrics``.
Not to be confused with ``app.metrics`` (performance telemetry).

Depends on:
    - ``app.metric_definitions.loader``, ``app.metric_definitions.models``: re-exports.

Used by:
    - ``app.prompts.schema_context``, ``app.tools.copomis_tools``, ``scripts.apply_metrics``.
"""

from app.metric_definitions.loader import get_metric_catalog, load_metric_catalog
from app.metric_definitions.models import (
    BalanceDefinition,
    MetricCatalog,
    MetricDefinition,
    MetricDefinitionError,
)

__all__ = [
    "BalanceDefinition",
    "MetricCatalog",
    "MetricDefinition",
    "MetricDefinitionError",
    "get_metric_catalog",
    "load_metric_catalog",
]
