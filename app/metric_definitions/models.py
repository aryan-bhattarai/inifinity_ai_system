"""Value objects for the metric definitions read from ``config/metrics.yaml``.

Domain layer. A ``MetricDefinition`` says which account heads are added (``add``) and taken away
(``subtract``) to form one metric; a head pattern is an exact leaf code (``30.1``) or a group
(``30.*``). ``BalanceDefinition`` is the account group that "balance" means. ``MetricCatalog``
holds both, in file order. The objects are frozen and hold no database or file access.

Depends on:

Used by:
    - ``app.metric_definitions.loader``: builds them from the YAML file.
    - ``app.metric_definitions.resolver``: expands the head patterns.
    - ``app.prompts.schema_context``, ``app.tools.copomis_tools``: build prompt and tool text.
    - ``scripts.apply_metrics``: writes them to the database.
"""

from dataclasses import dataclass

STOCK_KIND = "stock"
FLOW_KIND = "flow"
METRIC_KINDS = (STOCK_KIND, FLOW_KIND)
SUM_RULE = "SUM"
NET_RULE = "NET"
GROUP_SUFFIX = ".*"


class MetricDefinitionError(ValueError):
    """The metric definitions are invalid or do not fit the account heads in the database."""


@dataclass(frozen=True)
class MetricDefinition:
    """One metric: the account heads added up and, for net figures, the heads taken away."""

    name: str
    kind: str
    description: str
    add: tuple[str, ...]
    subtract: tuple[str, ...] = ()
    note: str | None = None

    @property
    def calculation_rule(self) -> str:
        """``NET`` when some heads are taken away, else ``SUM`` (the database's rule column)."""
        return NET_RULE if self.subtract else SUM_RULE


@dataclass(frozen=True)
class BalanceDefinition:
    """The account group whose sub-heads make up "balance", e.g. group ``90`` (Bank Balance)."""

    group: str
    label: str
    description: str

    @property
    def pattern(self) -> str:
        """The group as a head pattern, e.g. ``90.*``."""
        return f"{self.group}{GROUP_SUFFIX}"


@dataclass(frozen=True)
class MetricCatalog:
    """Every metric definition in file order, plus the meaning of "balance"."""

    metrics: tuple[MetricDefinition, ...]
    balance: BalanceDefinition

    @property
    def names(self) -> tuple[str, ...]:
        """Metric names in file order."""
        return tuple(metric.name for metric in self.metrics)

    def of_kind(self, kind: str) -> tuple[MetricDefinition, ...]:
        """The metrics of one kind (``stock`` or ``flow``), in file order."""
        return tuple(metric for metric in self.metrics if metric.kind == kind)

    def find(self, name: str) -> MetricDefinition | None:
        """The metric of that name, ignoring case and outer spaces, or None."""
        wanted = name.strip().casefold()
        return next((metric for metric in self.metrics if metric.name.casefold() == wanted), None)
