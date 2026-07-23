from abc import ABC, abstractmethod
from typing import Optional
from app.llm.models import LLMResponse


class LLMClient(ABC):
    """Abstract Base Class interface for all LLM providers (API & Hosted)."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """Generate a response for a prompt and return a standardized LLMResponse DTO."""
        pass
