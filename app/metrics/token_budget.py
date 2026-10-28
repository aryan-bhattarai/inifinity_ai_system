"""Token estimation, cumulative usage tracking and budget checks.

``TokenBudgetService`` estimates token counts for text with tiktoken (default ``cl100k_base``)
and falls back to roughly 4 characters per token if the encoder cannot be loaded. It accumulates
input and output totals across calls, answers ``check_budget`` against an optional maximum, and
builds LangSmith-style tracing metadata. These are local estimates and are independent of the
provider-reported usage handled in ``app.usage``.

Depends on:
    - ``tiktoken``: token encoding for estimates.

Used by:
    - ``tests/test_metrics.py``: unit tests.
    - No production importers in ``app/``.

Notes:
    - ``max_token_budget=None`` means unlimited; ``check_budget`` then always returns True.
    - Counters are plain ints without locking.
"""

from typing import Any

import tiktoken


class TokenBudgetService:
    """Token estimation, usage tracking, and LangSmith tracing metadata service."""

    def __init__(self, max_token_budget: int | None = None) -> None:
        self.max_token_budget = max_token_budget
        self._total_input_tokens: int = 0
        self._total_output_tokens: int = 0

    @property
    def total_input_tokens(self) -> int:
        """Return cumulative input token count."""
        return self._total_input_tokens

    @property
    def total_output_tokens(self) -> int:
        """Return cumulative output token count."""
        return self._total_output_tokens

    @property
    def total_tokens(self) -> int:
        """Return total tokens consumed across all calls."""
        return self._total_input_tokens + self._total_output_tokens

    def estimate_tokens(self, text: str, model_encoding: str = "cl100k_base") -> int:
        """Estimate token count for a text string using tiktoken with character fallback."""
        if not text:
            return 0
        try:
            encoding = tiktoken.get_encoding(model_encoding)
            return len(encoding.encode(text))
        except Exception:
            # Fallback estimation (~4 chars per token)
            return max(1, len(text) // 4)

    def track_usage(
        self,
        input_text: str,
        output_text: str,
        model_encoding: str = "cl100k_base",
    ) -> dict[str, int]:
        """Track input, output, and total token usage."""
        in_tokens = self.estimate_tokens(input_text, model_encoding)
        out_tokens = self.estimate_tokens(output_text, model_encoding)
        total = in_tokens + out_tokens

        self._total_input_tokens += in_tokens
        self._total_output_tokens += out_tokens

        return {
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
            "total_tokens": total,
        }

    def check_budget(self, estimated_tokens: int) -> bool:
        """Check if adding estimated tokens stays within the max_token_budget limit."""
        if self.max_token_budget is None:
            return True
        current_total = self._total_input_tokens + self._total_output_tokens
        return (current_total + estimated_tokens) <= self.max_token_budget

    def get_langsmith_metadata(
        self,
        input_text: str,
        output_text: str,
        model_name: str = "primary",
    ) -> dict[str, Any]:
        """Generate structured metadata for LangChain / LangSmith tracing integration."""
        usage = self.track_usage(input_text, output_text)
        return {
            "ls_provider": "langgraph",
            "ls_model_name": model_name,
            "token_usage": usage,
            "cumulative_total_tokens": self.total_tokens,
        }
