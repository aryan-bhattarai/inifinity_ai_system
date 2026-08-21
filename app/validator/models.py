from dataclasses import dataclass, field
from typing import Any


@dataclass
class APIResponseData:
    """Represents a structured API response."""

    status_code: int = 0
    data: dict[str, Any] = field(default_factory=dict)
    message: str = ""


class SchemaValidationException(Exception):
    """Raised when the tool arguments fail schema validation"""
