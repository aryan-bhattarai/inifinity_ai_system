"""Tests for LLM usage collection and cost calculation.

Covers ``UsageCallbackHandler`` (collects usage and model per call; a model name duplicated by
stream-chunk merging is collapsed; missing usage is flagged, not dropped; an unparseable response
never raises) and ``CostCalculator`` (turn cost is the sum of calls, precision for small turns,
provider prefixes and dated suffixes resolve to the priced model, longest prefix wins, unknown
model costs zero and is flagged, distinct ordered models, empty turn, a missing pricing file
degrades to an empty table).

Production modules under test: ``app.usage.callback``, ``app.usage.models``, ``app.usage.pricing``.

Depends on:
    - ``app.usage.callback``, ``app.usage.models``, ``app.usage.pricing``: code under test.
    - ``langchain_core``: ``AIMessage``, ``LLMResult`` used to build fake provider responses.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - Pure in-process tests; no provider is called.
"""

import unittest
from decimal import Decimal

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from app.usage.callback import UsageCallbackHandler
from app.usage.models import LLMCallUsage
from app.usage.pricing import CostCalculator, ModelPrice, PricingTable


def _llm_result(
    model: str | None, input_tokens: int | None = None, output_tokens: int = 0
) -> LLMResult:
    """Build an ``LLMResult`` with one message carrying the model name and token usage."""
    message = AIMessage(
        content="hi",
        response_metadata={"model_name": model} if model else {},
        usage_metadata=(
            {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            }
            if input_tokens is not None
            else None
        ),
    )
    return LLMResult(generations=[[ChatGeneration(message=message)]])


class UsageCallbackHandlerTests(unittest.TestCase):
    """What ``UsageCallbackHandler`` records from LLM end events."""

    def test_collects_usage_and_model_for_each_call(self) -> None:
        handler = UsageCallbackHandler()
        handler.on_llm_end(_llm_result("gpt-4o-mini", 100, 20))
        handler.on_llm_end(_llm_result("llama-3.3-70b", 300, 50))

        self.assertEqual(
            handler.calls,
            (
                LLMCallUsage("gpt-4o-mini", 100, 20),
                LLMCallUsage("llama-3.3-70b", 300, 50),
            ),
        )

    def test_model_name_duplicated_by_stream_chunk_merge_is_collapsed(self) -> None:
        handler = UsageCallbackHandler()
        handler.on_llm_end(_llm_result("openai/gpt-4o-miniopenai/gpt-4o-mini", 10, 5))
        handler.on_llm_end(_llm_result("abab", 1, 1))  # 'abab' is a repeat of 'ab'
        handler.on_llm_end(_llm_result("gpt-4o-mini", 1, 1))  # genuine names are untouched

        self.assertEqual(
            [call.model for call in handler.calls], ["openai/gpt-4o-mini", "ab", "gpt-4o-mini"]
        )

    def test_missing_usage_is_flagged_not_dropped(self) -> None:
        handler = UsageCallbackHandler()
        handler.on_llm_end(_llm_result("gpt-4o-mini"))

        (call,) = handler.calls
        self.assertFalse(call.usage_reported)
        self.assertEqual(call.total_tokens, 0)

    def test_unparseable_response_never_raises(self) -> None:
        handler = UsageCallbackHandler()
        handler.on_llm_end(object())  # type: ignore[arg-type]
        self.assertEqual(handler.calls, ())


class CostCalculatorTests(unittest.TestCase):
    """Pricing lookup and turn cost arithmetic of ``CostCalculator``."""

    def setUp(self) -> None:
        pricing = PricingTable(
            {
                "gpt-4o-mini": ModelPrice(Decimal("0.15"), Decimal("0.60")),
                "gpt-4o": ModelPrice(Decimal("2.50"), Decimal("10.00")),
            },
            version="test-v1",
        )
        self.calculator = CostCalculator(pricing)

    def test_turn_cost_is_sum_of_all_calls(self) -> None:
        turn = self.calculator.calculate(
            [
                LLMCallUsage("gpt-4o-mini", 1_000_000, 0),
                LLMCallUsage("gpt-4o-mini", 0, 1_000_000),
            ]
        )
        self.assertEqual(turn.total_cost_usd, Decimal("0.75000000"))
        self.assertEqual(turn.input_tokens, 1_000_000)
        self.assertEqual(turn.output_tokens, 1_000_000)
        self.assertEqual(turn.pricing_version, "test-v1")

    def test_small_turn_matches_expected_precision(self) -> None:
        turn = self.calculator.calculate([LLMCallUsage("gpt-4o-mini", 400, 100)])
        self.assertEqual(turn.total_cost_usd, Decimal("0.00012000"))

    def test_provider_prefix_and_dated_suffix_resolve_to_priced_model(self) -> None:
        turn = self.calculator.calculate(
            [LLMCallUsage("openai/gpt-4o-mini-2024-07-18", 1_000_000, 0)]
        )
        self.assertEqual(turn.total_cost_usd, Decimal("0.15000000"))
        self.assertTrue(turn.calls[0].priced)

    def test_longest_prefix_wins(self) -> None:
        turn = self.calculator.calculate([LLMCallUsage("gpt-4o-mini-x", 1_000_000, 0)])
        self.assertEqual(turn.total_cost_usd, Decimal("0.15000000"))

    def test_unknown_model_costs_zero_and_is_flagged(self) -> None:
        turn = self.calculator.calculate([LLMCallUsage("mystery-model", 500, 500)])
        self.assertEqual(turn.total_cost_usd, Decimal("0E-8"))
        self.assertFalse(turn.calls[0].priced)
        self.assertEqual(turn.total_tokens, 1000)

    def test_models_used_is_distinct_and_ordered(self) -> None:
        turn = self.calculator.calculate(
            [
                LLMCallUsage("gpt-4o-mini", 1, 1),
                LLMCallUsage("gpt-4o", 1, 1),
                LLMCallUsage("gpt-4o-mini", 1, 1),
            ]
        )
        self.assertEqual(turn.models_used, ("gpt-4o-mini", "gpt-4o"))

    def test_no_calls_yields_zero_turn(self) -> None:
        turn = self.calculator.calculate([])
        self.assertEqual(turn.total_tokens, 0)
        self.assertEqual(turn.models_used, ())

    def test_missing_pricing_file_degrades_to_empty_table(self) -> None:
        from pathlib import Path

        table = PricingTable.from_file(Path("does-not-exist.json"))
        self.assertIsNone(table.lookup("gpt-4o"))


if __name__ == "__main__":
    unittest.main()
