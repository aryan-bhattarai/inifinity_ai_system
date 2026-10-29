"""Tests for the size limits on what is sent to the model: tool result caps and the prompt budget."""

import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.tool_output import (
    OMITTED_NOTE,
    RESULT_TOO_LARGE,
    TEXT_TRUNCATED_MARKER,
    limit_tool_output,
)
from app.agent.utils import OMITTED_TOOL_RESULT, fit_to_budget, prune_messages

MAX_ROWS = 5
MAX_CHARS = 400


def rows(count: int) -> str:
    """A tool result with ``count`` rows, in the indented form the tools produce."""
    return json.dumps(
        [{"branch_code": f"{i:03d}", "value": i * 1.5} for i in range(count)], indent=2
    )


class LimitToolOutputTests(unittest.TestCase):
    def test_a_small_list_is_kept_whole(self) -> None:
        out = json.loads(limit_tool_output(rows(3), MAX_ROWS, MAX_CHARS))
        self.assertEqual(len(out), 3)

    def test_too_many_rows_are_cut_and_reported(self) -> None:
        out = json.loads(limit_tool_output(rows(50), MAX_ROWS, 100000))
        self.assertEqual((out["rows_shown"], out["rows_omitted"]), (5, 45))
        self.assertEqual(len(out["rows"]), 5)
        self.assertEqual(out["note"], OMITTED_NOTE)

    def test_the_character_limit_also_applies_and_output_stays_valid_json(self) -> None:
        text = limit_tool_output(rows(20), 30, 500)
        out = json.loads(text)
        self.assertLessEqual(len(text), 500)
        self.assertEqual(out["rows_shown"] + out["rows_omitted"], 20)
        self.assertGreater(out["rows_shown"], 0)

    def test_even_one_row_too_large_leaves_valid_json_with_no_rows(self) -> None:
        out = json.loads(limit_tool_output(rows(2), MAX_ROWS, 50))
        self.assertEqual(out["rows"], [])
        self.assertEqual(out["rows_omitted"], 2)

    def test_long_plain_text_is_cut_with_a_marker(self) -> None:
        text = limit_tool_output("x" * 1000, MAX_ROWS, MAX_CHARS)
        self.assertTrue(text.endswith(TEXT_TRUNCATED_MARKER))
        self.assertEqual(len(text), MAX_CHARS + len(TEXT_TRUNCATED_MARKER))

    def test_short_text_and_error_objects_pass_through(self) -> None:
        self.assertEqual(
            limit_tool_output("ERROR_NO_DATA_FOUND", MAX_ROWS, MAX_CHARS), "ERROR_NO_DATA_FOUND"
        )
        error = json.dumps({"error": "ACCESS_DENIED"})
        self.assertEqual(limit_tool_output(error, MAX_ROWS, MAX_CHARS), error)

    def test_a_large_object_keeps_its_summary_and_stays_valid_json(self) -> None:
        series = {
            "metric": "Total Deposits",
            "summary": {"first": 1.0, "last": 2.0},
            "points": [{"period": f"2025-{i:03d}", "value": i * 1.5} for i in range(300)],
        }
        text = limit_tool_output(json.dumps(series), MAX_ROWS, 2000)
        out = json.loads(text)
        self.assertLessEqual(len(text), 2000)
        self.assertEqual(out["summary"], series["summary"])
        self.assertEqual(out["points"], series["points"][: len(out["points"])])
        self.assertEqual(len(out["points"]) + out["points_omitted"], 300)
        self.assertEqual(out["size_note"], OMITTED_NOTE)

    def test_the_longest_list_of_an_object_is_shortened_first(self) -> None:
        payload = {"short": [1, 2], "long": list(range(500))}
        out = json.loads(limit_tool_output(json.dumps(payload), MAX_ROWS, 600))
        self.assertEqual(out["short"], [1, 2])
        self.assertIn("long_omitted", out)

    def test_an_object_that_cannot_be_shortened_becomes_an_error(self) -> None:
        out = json.loads(limit_tool_output(json.dumps({"text": "x" * 1000}), MAX_ROWS, MAX_CHARS))
        self.assertEqual(out, {"error": RESULT_TOO_LARGE})


def conversation(tool_sizes: list[int]) -> list:
    """One question followed by a tool call and a tool result of each given size."""
    messages: list = [HumanMessage(content="total balance?")]
    for number, size in enumerate(tool_sizes):
        call_id = f"call-{number}"
        messages.append(
            AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": call_id}])
        )
        messages.append(ToolMessage(content="d" * size, name="t", tool_call_id=call_id))
    return messages


class PromptBudgetTests(unittest.TestCase):
    def test_messages_within_budget_are_unchanged(self) -> None:
        messages = conversation([100, 100])
        self.assertEqual(fit_to_budget(messages, 100000), messages)

    def test_oldest_tool_results_are_shortened_first(self) -> None:
        messages = conversation([5000, 5000, 5000])
        fitted = fit_to_budget(messages, 6000)
        tool_texts = [m.content for m in fitted if isinstance(m, ToolMessage)]
        self.assertEqual(tool_texts[0], OMITTED_TOOL_RESULT)
        self.assertEqual(tool_texts[1], OMITTED_TOOL_RESULT)
        self.assertEqual(len(tool_texts[2]), 5000)

    def test_every_tool_call_keeps_its_answer(self) -> None:
        fitted = fit_to_budget(conversation([5000, 5000]), 10)
        self.assertEqual(len(fitted), 5)
        ids = [m.tool_call_id for m in fitted if isinstance(m, ToolMessage)]
        self.assertEqual(ids, ["call-0", "call-1"])

    def test_the_original_messages_are_not_modified(self) -> None:
        messages = conversation([5000, 5000])
        fit_to_budget(messages, 10)
        self.assertEqual(len(messages[2].content), 5000)

    def test_prune_messages_applies_both_turn_pruning_and_budget(self) -> None:
        old = conversation([100])
        new = conversation([5000, 5000])
        pruned = prune_messages(old + new, num_turns=1, max_chars=6000)
        self.assertEqual(sum(isinstance(m, HumanMessage) for m in pruned), 1)
        tool_texts = [m.content for m in pruned if isinstance(m, ToolMessage)]
        self.assertEqual(tool_texts[0], OMITTED_TOOL_RESULT)
        self.assertEqual(len(tool_texts[1]), 5000)


if __name__ == "__main__":
    unittest.main()
