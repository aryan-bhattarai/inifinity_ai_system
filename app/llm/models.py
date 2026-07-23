from dataclasses import dataclass, field
from typing import Any, Dict, Optional


class LLMServiceException(Exception):
    """Base exception raised for LLM service and generation failures."""

    pass


@dataclass(frozen=True)
class LLMResponse:
    """Standardized response Data Transfer Object returned by all LLM clients."""

    content: str
    provider: str
    model_name: str
    input_tokens: int = 0
    output_tokens: int = 0
    finish_reason: Optional[str] = None
    raw_response: Optional[Dict[str, Any]] = field(default=None)

    @property
    def total_tokens(self) -> int:
        """Returns total tokens consumed."""
        return self.input_tokens + self.output_tokens
