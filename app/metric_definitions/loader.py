"""Reads and validates ``config/metrics.yaml``, the single source of the metric formulas.

Domain layer. ``parse_metric_catalog`` turns the parsed YAML into a ``MetricCatalog`` and rejects
anything malformed: unknown keys, a missing field, a name the data service would refuse, a
duplicate name, a kind other than stock/flow, a head pattern that is not ``30.1`` or ``30.*``,
or a pattern listed twice. ``load_metric_catalog`` reads a file; ``get_metric_catalog`` reads the
configured file once per process. Checks that need the account heads in the database (does the
head exist, is it a leaf) are in ``app.metric_definitions.resolver``.

Depends on:
    - ``app.config``: ``get_settings`` for ``METRIC_DEFINITIONS_FILE``.
    - ``app.metric_definitions.models``: the value objects and ``MetricDefinitionError``.
    - ``yaml``: ``safe_load`` only (no Python object construction from the file).

Used by:
    - ``app.prompts.schema_context``, ``app.tools.copomis_tools``: prompt and tool text.
    - ``scripts.apply_metrics``: the definitions written to the database.
    - ``tests/test_metric_definitions.py``.

Notes:
    - A broken file stops the service at import (fail closed): the AI never runs with metric
      descriptions that cannot be trusted.
"""

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.config import get_settings
from app.metric_definitions.models import (
    GROUP_SUFFIX,
    METRIC_KINDS,
    BalanceDefinition,
    MetricCatalog,
    MetricDefinition,
    MetricDefinitionError,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Same rule as the data service's metric name check, so every defined metric can be queried.
_METRIC_NAME = re.compile(r"^[A-Za-z &]{1,50}$")
_HEAD_PATTERN = re.compile(r"^\d{1,5}(\.\d{1,5}){0,4}(\.\*)?$")
_GROUP_CODE = re.compile(r"^\d{1,5}$")
MAX_TEXT_LENGTH = 500

_TOP_KEYS = frozenset({"balance", "metrics"})
_BALANCE_KEYS = frozenset({"group", "label", "description"})
_METRIC_REQUIRED = frozenset({"name", "kind", "description", "add"})
_METRIC_KEYS = _METRIC_REQUIRED | {"subtract", "note"}


def _mapping(value: Any, where: str, allowed: frozenset[str], required: frozenset[str]) -> dict:
    """``value`` as a dict with only ``allowed`` keys and every ``required`` key."""
    if not isinstance(value, dict):
        raise MetricDefinitionError(f"{where}: expected a mapping of fields.")
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise MetricDefinitionError(f"{where}: unknown field(s) {', '.join(unknown)}.")
    missing = sorted(required - set(value))
    if missing:
        raise MetricDefinitionError(f"{where}: missing field(s) {', '.join(missing)}.")
    return value


def _text(value: Any, where: str) -> str:
    """A non-empty single-line string of at most ``MAX_TEXT_LENGTH`` characters."""
    if not isinstance(value, str) or not value.strip():
        raise MetricDefinitionError(f"{where}: expected non-empty text.")
    if "\n" in value or len(value) > MAX_TEXT_LENGTH:
        raise MetricDefinitionError(
            f"{where}: must be one line of at most {MAX_TEXT_LENGTH} characters."
        )
    return value.strip()


def _patterns(value: Any, where: str) -> tuple[str, ...]:
    """A list of distinct head patterns (``30.1`` or ``30.*``)."""
    if not isinstance(value, list):
        raise MetricDefinitionError(f"{where}: expected a list of account heads.")
    patterns = tuple(str(item).strip() for item in value)
    for pattern in patterns:
        if not _HEAD_PATTERN.match(pattern):
            raise MetricDefinitionError(
                f"{where}: '{pattern}' is not an account head such as 30.1 or a group such as 30{GROUP_SUFFIX}."
            )
    if len(set(patterns)) != len(patterns):
        raise MetricDefinitionError(f"{where}: an account head is listed twice.")
    return patterns


def _metric(raw: Any, position: int) -> MetricDefinition:
    """One validated metric entry."""
    where = f"metrics[{position}]"
    raw = _mapping(raw, where, _METRIC_KEYS, _METRIC_REQUIRED)
    name = _text(raw["name"], f"{where}.name")
    where = f"metric '{name}'"
    if not _METRIC_NAME.match(name):
        raise MetricDefinitionError(f"{where}: a name may hold only letters, spaces and &.")
    kind = _text(raw["kind"], f"{where}.kind")
    if kind not in METRIC_KINDS:
        raise MetricDefinitionError(f"{where}: kind must be one of {', '.join(METRIC_KINDS)}.")
    add = _patterns(raw["add"], f"{where}.add")
    if not add:
        raise MetricDefinitionError(f"{where}: 'add' needs at least one account head.")
    subtract = _patterns(raw.get("subtract") or [], f"{where}.subtract")
    both = sorted(set(add) & set(subtract))
    if both:
        raise MetricDefinitionError(f"{where}: {', '.join(both)} is both added and subtracted.")
    note = raw.get("note")
    return MetricDefinition(
        name=name,
        kind=kind,
        description=_text(raw["description"], f"{where}.description"),
        add=add,
        subtract=subtract,
        note=None if note is None else _text(note, f"{where}.note"),
    )


def _balance(raw: Any) -> BalanceDefinition:
    """The validated ``balance`` entry."""
    raw = _mapping(raw, "balance", _BALANCE_KEYS, _BALANCE_KEYS)
    group = str(raw["group"]).strip()
    if not _GROUP_CODE.match(group):
        raise MetricDefinitionError("balance.group: expected a group number such as 90.")
    return BalanceDefinition(
        group=group,
        label=_text(raw["label"], "balance.label"),
        description=_text(raw["description"], "balance.description"),
    )


def parse_metric_catalog(document: Any) -> MetricCatalog:
    """The catalog from a parsed YAML document; raises ``MetricDefinitionError`` when invalid."""
    document = _mapping(document, "metrics file", _TOP_KEYS, _TOP_KEYS)
    if not isinstance(document["metrics"], list) or not document["metrics"]:
        raise MetricDefinitionError("metrics: expected a non-empty list.")
    metrics = tuple(_metric(raw, i) for i, raw in enumerate(document["metrics"]))
    names = [metric.name.lower() for metric in metrics]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise MetricDefinitionError(f"metrics: duplicate name(s) {', '.join(duplicates)}.")
    return MetricCatalog(metrics=metrics, balance=_balance(document["balance"]))


def resolve_definitions_path(configured: str) -> Path:
    """The configured path, read relative to the project root unless absolute."""
    path = Path(configured)
    return path if path.is_absolute() else PROJECT_ROOT / path


def load_metric_catalog(path: Path) -> MetricCatalog:
    """Reads and validates one metrics file."""
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise MetricDefinitionError(f"Cannot read the metrics file {path.name}: {exc}") from exc
    return parse_metric_catalog(document)


@lru_cache(maxsize=1)
def get_metric_catalog() -> MetricCatalog:
    """The configured metric catalog, read once per process."""
    return load_metric_catalog(resolve_definitions_path(get_settings().METRIC_DEFINITIONS_FILE))
