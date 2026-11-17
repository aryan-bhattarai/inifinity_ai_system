"""Expands a metric's head patterns into the exact leaf heads and signs to store.

Domain layer, no database access: the caller passes the account heads. ``30.*`` becomes every
leaf head whose code starts with ``30.``; an exact code must name an existing leaf head (a group's
total row such as ``30`` is refused, it would count the money twice). Every pattern must match at
least one head, and no head may be reached twice (e.g. ``30.*`` and ``30.1``, or a head both added
and subtracted), so a typo or an overlap fails loudly instead of changing a figure silently.

Depends on:
    - ``app.metric_definitions.models``: ``MetricCatalog``, ``MetricDefinition``,
      ``MetricDefinitionError``, ``GROUP_SUFFIX``.

Used by:
    - ``scripts.apply_metrics``: the rows written to ``MAP_METRIC_ACCOUNT``.
    - ``tests/test_metric_definitions.py``.
"""

from dataclasses import dataclass

from app.metric_definitions.models import (
    GROUP_SUFFIX,
    MetricCatalog,
    MetricDefinition,
    MetricDefinitionError,
)

ADD_SIGN = 1
SUBTRACT_SIGN = -1


@dataclass(frozen=True)
class AccountHead:
    """One row of the chart of accounts: its code and whether it is a leaf (not a group total)."""

    code: str
    is_leaf: bool


def _matches(pattern: str, heads: tuple[AccountHead, ...], metric: str) -> list[str]:
    """The leaf head codes one pattern names; raises when it names nothing usable."""
    if pattern.endswith(GROUP_SUFFIX):
        prefix = pattern[: -len("*")]
        codes = [head.code for head in heads if head.is_leaf and head.code.startswith(prefix)]
        if not codes:
            raise MetricDefinitionError(
                f"metric '{metric}': {pattern} matches no leaf account head."
            )
        return codes
    head = next((head for head in heads if head.code == pattern), None)
    if head is None:
        raise MetricDefinitionError(f"metric '{metric}': account head {pattern} does not exist.")
    if not head.is_leaf:
        raise MetricDefinitionError(
            f"metric '{metric}': {pattern} is a group total; use {pattern}{GROUP_SUFFIX} for its heads."
        )
    return [pattern]


def resolve_metric(metric: MetricDefinition, heads: tuple[AccountHead, ...]) -> dict[str, int]:
    """Leaf head code -> sign (+1 added, -1 subtracted) for one metric."""
    resolved: dict[str, int] = {}
    for patterns, sign in ((metric.add, ADD_SIGN), (metric.subtract, SUBTRACT_SIGN)):
        for pattern in patterns:
            for code in _matches(pattern, heads, metric.name):
                if code in resolved:
                    raise MetricDefinitionError(
                        f"metric '{metric.name}': account head {code} is reached twice (check {pattern})."
                    )
                resolved[code] = sign
    return resolved


def resolve_catalog(
    catalog: MetricCatalog, heads: tuple[AccountHead, ...]
) -> dict[str, dict[str, int]]:
    """Metric name -> (head code -> sign) for every metric of the catalog."""
    return {metric.name: resolve_metric(metric, heads) for metric in catalog.metrics}
