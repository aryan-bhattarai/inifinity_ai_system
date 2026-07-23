import unittest
from app.llm import (
    LLMClient,
    LLMMetricsMiddleware,
    LLMResponse,
    LLMService,
    LLMServiceException,
)
from app.metrics import MetricsCollector, TokenBudgetService


class MockSuccessLLMClient(LLMClient):
    """Mock LLM client that returns successful response."""

    def __init__(self, content: str = "Mock answer") -> None:
        self.content = content

    def generate(self, prompt: str, system_prompt=None, temperature=0.0, max_tokens=None) -> LLMResponse:
        return LLMResponse(
            content=self.content,
            provider="mock",
            model_name="mock-model",
            input_tokens=10,
            output_tokens=15,
        )


class MockFailingLLMClient(LLMClient):
    """Mock LLM client that throws an exception."""

    def generate(self, prompt: str, system_prompt=None, temperature=0.0, max_tokens=None) -> LLMResponse:
        raise LLMServiceException("Service unavailable")


class TestLLMMetricsMiddleware(unittest.TestCase):
    """Test suite for LLMMetricsMiddleware."""

    def setUp(self) -> None:
        self.metrics = MetricsCollector()
        self.token_budget = TokenBudgetService(max_token_budget=500)
        self.mock_client = MockSuccessLLMClient("Generated SQL: SELECT * FROM users;")
        self.service = LLMService(primary_client=self.mock_client)
        self.middleware = LLMMetricsMiddleware(
            service=self.service,
            metrics=self.metrics,
            token_budget=self.token_budget,
        )

    def test_middleware_tracks_timing_and_request_counter(self) -> None:
        res = self.middleware.generate(prompt="Show all users", system_prompt="SQL Generator")
        self.assertEqual(res.content, "Generated SQL: SELECT * FROM users;")

        summary = self.metrics.getSummary()
        self.assertEqual(summary["counters"]["request_count"], 1)
        self.assertIn("llm_response_time", summary["timings"])
        self.assertEqual(summary["timings"]["llm_response_time"]["count"], 1)
        self.assertGreater(summary["timings"]["llm_response_time"]["min_ms"], 0.0)

    def test_middleware_tracks_token_usage(self) -> None:
        initial_tokens = self.token_budget.total_tokens
        self.middleware.generate(prompt="What is our total revenue for Q3 2025?")
        self.assertGreater(self.token_budget.total_tokens, initial_tokens)

    def test_middleware_exceeds_token_budget_raises_exception(self) -> None:
        strict_budget = TokenBudgetService(max_token_budget=2)
        middleware = LLMMetricsMiddleware(
            service=self.service,
            metrics=self.metrics,
            token_budget=strict_budget,
        )

        with self.assertRaises(LLMServiceException):
            middleware.generate(prompt="This is a long prompt that exceeds token budget")

    def test_middleware_increments_error_count_on_failure(self) -> None:
        failing_client = MockFailingLLMClient()
        failing_service = LLMService(primary_client=failing_client)
        middleware = LLMMetricsMiddleware(
            service=failing_service,
            metrics=self.metrics,
            token_budget=self.token_budget,
        )

        with self.assertRaises(LLMServiceException):
            middleware.generate(prompt="Failing request")

        summary = self.metrics.getSummary()
        self.assertEqual(summary["counters"]["error_count"], 1)


if __name__ == "__main__":
    unittest.main()
