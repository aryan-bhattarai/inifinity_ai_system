from typing import Optional
from app.llm.models import LLMResponse, LLMServiceException
from app.llm.service import LLMService
from app.metrics.collector import MetricsCollector
from app.metrics.token_budget import TokenBudgetService


class LLMMetricsMiddleware:
    """Decorator middleware wrapping LLMService to track request telemetry metrics and token usage."""

    def __init__(
        self,
        service: LLMService,
        metrics: Optional[MetricsCollector] = None,
        token_budget: Optional[TokenBudgetService] = None,
    ) -> None:
        self.service = service
        self.metrics = metrics
        self.token_budget = token_budget

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """Generate LLM response while recording execution timing, request/error counters, and token usage."""
        # 1. Token budget pre-check
        if self.token_budget:
            estimated_tokens = self.token_budget.estimate_tokens(prompt)
            if not self.token_budget.check_budget(estimated_tokens):
                raise LLMServiceException("Token budget limit exceeded for this request.")

        # 2. Execute LLM call with response timing context manager
        if self.metrics:
            with self.metrics.measure_timing("llm_response_time"):
                try:
                    response = self.service.generate(
                        prompt=prompt,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    self.metrics.increment("request_count")
                except Exception as e:
                    self.metrics.increment("error_count")
                    raise e
        else:
            response = self.service.generate(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            )

        # 3. Track actual token usage after LLM response
        if self.token_budget:
            self.token_budget.track_usage(prompt, response.content)

        return response
