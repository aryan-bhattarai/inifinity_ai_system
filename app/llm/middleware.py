from typing import Optional, List
from langchain_core.messages import BaseMessage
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

    def invoke(self, messages: List[BaseMessage]) -> BaseMessage:
        """Invoke LLM service while recording execution timing, request/error counters, and token usage."""
        
        # We squash messages to string just for token budget estimation
        prompt_str = "\\n".join(str(m.content) for m in messages)
        
        # 1. Token budget pre-check
        if self.token_budget:
            estimated_tokens = self.token_budget.estimate_tokens(prompt_str)
            if not self.token_budget.check_budget(estimated_tokens):
                raise RuntimeError("Token budget limit exceeded for this request.")

        # 2. Execute LLM call with response timing context manager
        if self.metrics:
            with self.metrics.measure_timing("llm_response_time"):
                try:
                    response = self.service.invoke(messages)
                    self.metrics.increment("request_count")
                except Exception as e:
                    self.metrics.increment("error_count")
                    raise e
        else:
            response = self.service.invoke(messages)

        # 3. Track actual token usage after LLM response
        if self.token_budget:
            # Langchain AIMessage often includes token usage metadata
            usage_metadata = getattr(response, "usage_metadata", None)
            if usage_metadata:
                self.token_budget.track_usage(prompt_str, str(response.content))
                # Future: track accurate usage using usage_metadata["input_tokens"] etc.

        return response
