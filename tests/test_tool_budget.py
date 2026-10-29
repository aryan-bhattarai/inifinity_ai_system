"""Tests for the per-question tool-call budget and for the data-range sentence in prompts."""

import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.nodes import tool_execution_node as node
from app.prompts.balance_prompt import get_balance_prompt
from app.services import copomis_data_service as data_service

LIMIT = 5


class FakeTool:
    """A tool that records how often it ran."""

    name = "fake_tool"

    def __init__(self) -> None:
        self.runs = 0

    def invoke(self, args: dict, config: dict | None = None) -> str:
        self.runs += 1
        return '{"ok": true}'


def ai_with_calls(count: int, start: int = 0) -> AIMessage:
    """An AI message asking for ``count`` calls of the fake tool."""
    calls = [{"name": "fake_tool", "args": {}, "id": f"c{start + i}"} for i in range(count)]
    return AIMessage(content="", tool_calls=calls)


def run_node(messages: list, tool: FakeTool) -> list[ToolMessage]:
    """Runs the node with the fake tool and a limit of ``LIMIT`` calls per question."""
    settings = SimpleNamespace(
        MAX_TOOL_CALLS_PER_TURN=LIMIT, MAX_TOOL_RESULT_ROWS=30, MAX_TOOL_RESULT_CHARS=12000
    )
    with (
        patch.object(node, "all_tools", [tool]),
        patch.object(node, "get_settings", return_value=settings),
    ):
        return node.tool_execution_node({"messages": messages, "user_context": {}})["messages"]


class ToolBudgetTests(unittest.TestCase):
    def test_calls_within_the_limit_all_run(self) -> None:
        tool = FakeTool()
        out = run_node([HumanMessage(content="q"), ai_with_calls(3)], tool)
        self.assertEqual(tool.runs, 3)
        self.assertEqual(len(out), 3)

    def test_calls_over_the_limit_are_not_run_but_still_answered(self) -> None:
        tool = FakeTool()
        out = run_node([HumanMessage(content="q"), ai_with_calls(8)], tool)
        self.assertEqual(tool.runs, LIMIT)
        self.assertEqual([m.tool_call_id for m in out], [f"c{i}" for i in range(8)])
        skipped = [m for m in out if m.content.startswith(node.NOT_RUN_PREFIX)]
        self.assertEqual(len(skipped), 3)
        self.assertIn(str(LIMIT), skipped[0].content)

    def test_the_budget_carries_over_to_later_rounds_of_the_same_question(self) -> None:
        tool = FakeTool()
        earlier = [
            HumanMessage(content="q"),
            ai_with_calls(4),
            *[ToolMessage(content="{}", name="fake_tool", tool_call_id=f"c{i}") for i in range(4)],
            ai_with_calls(3, start=10),
        ]
        out = run_node(earlier, tool)
        self.assertEqual(tool.runs, 1)
        self.assertEqual(sum(m.content.startswith(node.NOT_RUN_PREFIX) for m in out), 2)

    def test_skipped_calls_do_not_use_up_the_budget(self) -> None:
        messages = [
            HumanMessage(content="q"),
            ToolMessage(
                content=node.NOT_RUN_MESSAGE.format(limit=LIMIT), name="t", tool_call_id="x"
            ),
        ]
        self.assertEqual(node.calls_run_this_turn(messages), 0)

    def test_a_new_question_starts_with_a_fresh_budget(self) -> None:
        messages = [
            HumanMessage(content="first"),
            *[ToolMessage(content="{}", name="t", tool_call_id=f"c{i}") for i in range(5)],
            HumanMessage(content="second"),
        ]
        self.assertEqual(node.calls_run_this_turn(messages), 0)


class DataRangeTests(unittest.TestCase):
    def test_the_note_names_the_first_and_last_date(self) -> None:
        with patch.object(
            data_service, "_load_date_range", return_value=("2024-07-16", "2025-07-15")
        ):
            note = data_service.get_data_range_note()
        self.assertIn("from 2024-07-16 to 2025-07-15", note)

    def test_no_note_and_todays_date_when_the_database_is_unavailable(self) -> None:
        with patch.object(data_service, "_load_date_range", return_value=None):
            self.assertEqual(data_service.get_data_range_note(), "")
            self.assertRegex(data_service.get_dynamic_anchor_date(), r"^\d{4}-\d{2}-\d{2}$")

    def test_the_anchor_date_is_the_latest_date(self) -> None:
        with patch.object(
            data_service, "_load_date_range", return_value=("2024-07-16", "2025-07-15")
        ):
            self.assertEqual(data_service.get_dynamic_anchor_date(), "2025-07-15")

    def test_prompts_carry_the_range(self) -> None:
        with patch.object(
            data_service, "_load_date_range", return_value=("2024-07-16", "2025-07-15")
        ):
            prompt = get_balance_prompt()
        self.assertTrue(re.search(r"Data exists only from 2024-07-16 to 2025-07-15", prompt))


if __name__ == "__main__":
    unittest.main()
