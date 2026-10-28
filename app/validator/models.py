"""Small value types used around LLM output and tool argument validation.

``APIResponseData`` is a mutable dataclass for a structured API response (status code, data
dict, message). ``SchemaValidationException`` is raised when tool arguments fail schema
validation.

Depends on:
    - No project modules (stdlib only).

Used by:
    - No importers; nothing in ``app/``, ``tests/`` or ``scripts/`` currently imports these types.
"""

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
