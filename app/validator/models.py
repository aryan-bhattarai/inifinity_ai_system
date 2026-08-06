from dataclasses import dataclass, field
from typing import Any, Dict

@dataclass
class APIResponseData:
    """Represents a structured API response."""
    status_code: int = 0
    data: Dict[str, Any] = field(default_factory=dict)
    message: str = ""

class SchemaValidationException(Exception):
    """Raised when the tool arguments fail schema validation"""
    pass
