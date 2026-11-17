"""Compares the metric file with the database and works out what applying it would change.

Domain layer, no database access: the caller passes what is stored today. ``build_sync_plan``
returns one ``MetricChange`` per metric that differs (new metric, heads added, heads removed,
signs flipped, or only its texts), and refuses a file that drops or renames a stored metric
(the ratio procedure and the stored history use the names). ``metric_totals`` adds up one day's
balances under a mapping, so the effect of a change can be shown in money before it is applied.

Depends on:
    - ``app.metric_definitions.models``: ``MetricCatalog``, ``MetricDefinition``,
      ``MetricDefinitionError``.

Used by:
    - ``scripts.apply_metrics``.
    - ``tests/test_metric_definitions.py``.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from app.metric_definitions.models import MetricCatalog, MetricDefinition, MetricDefinitionError

Mapping = dict[str, dict[str, int]]  # metric name -> (head code -> sign)


@dataclass(frozen=True)
class StoredMetric:
    """The texts stored for one metric in ``DIM_METRIC_GROUP``."""

    description: str
    calculation_rule: str
    note: str | None


@dataclass(frozen=True)
class MetricChange:
    """What applying the file changes for one metric."""

    name: str
    is_new: bool = False
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    sign_flipped: tuple[str, ...] = ()
    text_changed: tuple[str, ...] = ()

    @property
    def changes_formula(self) -> bool:
        """True when the set of heads or their signs change (the figures change)."""
        return self.is_new or bool(self.added or self.removed or self.sign_flipped)


@dataclass(frozen=True)
class SyncPlan:
    """Every change, in file order; empty when the database already matches the file."""

    changes: tuple[MetricChange, ...] = field(default_factory=tuple)

    @property
    def formula_changes(self) -> tuple[MetricChange, ...]:
        """The changes that alter figures (they need a recompute)."""
        return tuple(change for change in self.changes if change.changes_formula)


def _text_changes(metric: MetricDefinition, stored: StoredMetric) -> tuple[str, ...]:
    """The names of the stored text fields that differ from the file."""
    fields = {
        "description": (metric.description, stored.description),
        "calculation_rule": (metric.calculation_rule, stored.calculation_rule),
        "note": (metric.note, stored.note),
    }
    return tuple(name for name, (wanted, current) in fields.items() if wanted != current)


def _change(
    metric: MetricDefinition, wanted: dict[str, int], current: dict[str, int], stored: StoredMetric
) -> MetricChange:
    """The difference for one metric that is already stored."""
    return MetricChange(
        name=metric.name,
        added=tuple(code for code in wanted if code not in current),
        removed=tuple(code for code in current if code not in wanted),
        sign_flipped=tuple(
            code for code in wanted if code in current and current[code] != wanted[code]
        ),
        text_changed=_text_changes(metric, stored),
    )


def build_sync_plan(
    catalog: MetricCatalog,
    wanted: Mapping,
    stored_metrics: dict[str, StoredMetric],
    stored_mapping: Mapping,
) -> SyncPlan:
    """The changes that make the database match the file; raises if a stored metric is dropped."""
    dropped = sorted(set(stored_metrics) - set(catalog.names))
    if dropped:
        raise MetricDefinitionError(
            f"The file no longer defines {', '.join(dropped)}, which the database holds. Removing or "
            "renaming a metric is not supported: put it back in config/metrics.yaml."
        )
    changes = []
    for metric in catalog.metrics:
        if metric.name not in stored_metrics:
            changes.append(
                MetricChange(name=metric.name, is_new=True, added=tuple(wanted[metric.name]))
            )
            continue
        change = _change(
            metric,
            wanted[metric.name],
            stored_mapping.get(metric.name, {}),
            stored_metrics[metric.name],
        )
        if change.changes_formula or change.text_changed:
            changes.append(change)
    return SyncPlan(changes=tuple(changes))


def metric_totals(mapping: Mapping, balances: dict[str, Decimal]) -> dict[str, Decimal]:
    """Metric name -> sum of sign x balance over its heads (``balances``: head code -> amount)."""
    return {
        name: sum(
            (balances.get(code, Decimal(0)) * sign for code, sign in heads.items()), Decimal(0)
        )
        for name, heads in mapping.items()
    }
