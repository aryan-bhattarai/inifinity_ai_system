from dataclasses import dataclass, field
from typing import Any, List


@dataclass
class QueryResult:
    """Represents a structured database query result."""

    columns: List[str] = field(default_factory=list)
    rows: List[List[Any]] = field(default_factory=list)
    row_count: int = 0
    execution_time_ms: float = 0.0
