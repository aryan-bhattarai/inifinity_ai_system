"""Tests that a data answer is only released when data was fetched for the current question.

Covers the grounding rules (``app.agent.grounding``): turn boundary, which tool results count as
evidence, the required tool call before evidence exists, and the figure check; the node and its
route (``app.agent.nodes.grounding_check_node``); the executor call options
(``app.agent.executor_call``); that a withheld turn is not kept in memory
(``app.agent.nodes.save_memory_node``); and, end to end through the compiled graph, that an
executor answering from memory gets the fixed apology instead of its invented figure.

Depends on:
    - ``unittest.mock``: patches the Guard pipeline, the classifier client, the executor model
      and the Redis memory, so no network service is called.
"""

import unittest
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.executor_call import prepare_executor_call
from app.agent.graph import build_graph
from app.agent.grounding import (
    REQUIRED_TOOL_CHOICE,
    current_turn,
    has_data_evidence,
    tool_call_options,
    unverified_figures,
)
from app.agent.nodes.grounding_check_node import (
    GROUNDED_NEXT,
    UNGROUNDED_NEXT,
    grounding_check_node,
    route_from_grounding,
)
from app.agent.nodes.save_memory_node import save_memory_node
from app.agent.nodes.tool_execution_node import NOT_RUN_PREFIX

DEPOSITS = '[{"metric_name": "Total Deposits", "total": 474759726.56, "date_ad": "2025-07-15"}]'
LOANS = '[{"metric_name": "Total Loans", "total": 390235789.8}]'
INVENTED = "Total loans are Rs. 289,456,789.12, up 2.3% from yesterday."


def tool(name: str, content: str, call_id: str = "c1") -> ToolMessage:
    """A tool result as ``tool_execution_node`` writes it."""
    return ToolMessage(content=content, name=name, tool_call_id=call_id)


def deposits_turn_then(question: str, *rest) -> list:
    """A first question answered from data, then ``question`` and ``rest``."""
    return [
        HumanMessage("What are our total deposits?"),
        tool("get_metric_totals", DEPOSITS),
        AIMessage("Total deposits are Rs. 474,759,726.56."),
        HumanMessage(question),
        *rest,
    ]


class GroundingRuleTests(unittest.TestCase):
    def test_the_turn_starts_after_the_latest_question(self) -> None:
        messages = deposits_turn_then("and loans?", AIMessage(INVENTED))

        self.assertEqual([AIMessage(INVENTED)], current_turn(messages))

    def test_data_from_the_previous_question_is_no_evidence(self) -> None:
        messages = deposits_turn_then("and loans?", AIMessage(INVENTED))

        self.assertFalse(has_data_evidence(messages))

    def test_a_data_tool_of_this_turn_is_evidence(self) -> None:
        messages = deposits_turn_then("and loans?", tool("get_metric_totals", LOANS))

        self.assertTrue(has_data_evidence(messages))

    def test_helpers_refused_calls_and_unknown_tools_are_no_evidence(self) -> None:
        for result in (
            tool("get_date_info", '[{"date_ad": "2025-07-15"}]'),
            tool("generate_analytical_chart", "chart ready"),
            tool("get_metric_totals", f"{NOT_RUN_PREFIX} the limit was reached."),
            tool("get_secret_numbers", "Execution Error: there is no tool named that."),
        ):
            with self.subTest(result.name):
                self.assertFalse(has_data_evidence([HumanMessage("q"), result]))

    def test_a_tool_call_is_required_until_there_is_evidence(self) -> None:
        before = deposits_turn_then("and loans?")
        after = deposits_turn_then("and loans?", tool("get_metric_totals", LOANS))

        self.assertEqual({"tool_choice": REQUIRED_TOOL_CHOICE}, tool_call_options(before))
        self.assertEqual({}, tool_call_options(after))


class FigureCheckTests(unittest.TestCase):
    def messages(self, *results: ToolMessage) -> list:
        return [HumanMessage("q"), *results]

    def test_figures_from_the_data_pass_in_any_grouping(self) -> None:
        messages = self.messages(tool("get_metric_totals", DEPOSITS))

        for answer in (
            "Rs. 474,759,726.56",
            "Rs. 47,47,59,726.56",
            "474759726.56",
            "Rs. 474,759,727",
        ):
            with self.subTest(answer):
                self.assertEqual((), unverified_figures(answer, messages))

    def test_a_fraction_may_be_shown_as_a_percentage(self) -> None:
        messages = self.messages(tool("get_ratios", '[{"cd_ratio": 0.82199}]'))

        self.assertEqual((), unverified_figures("The CD ratio is 82.2%.", messages))

    def test_negative_figures_are_compared_by_size(self) -> None:
        messages = self.messages(tool("get_metric_totals", '[{"total": -2156920.01}]'))

        self.assertEqual((), unverified_figures("Equity is Rs. -2,156,920.01.", messages))

    def test_invented_figures_are_listed_and_dates_are_ignored(self) -> None:
        messages = self.messages(tool("get_metric_totals", LOANS))
        answer = "On 2082-03-31 loans were Rs. 289,456,789.12 (branch 001), up 2.3%."

        self.assertEqual(("289,456,789.12", "2.3"), unverified_figures(answer, messages))


class GroundingNodeTests(unittest.TestCase):
    def test_an_answer_without_data_is_withheld(self) -> None:
        state = {"messages": deposits_turn_then("and loans?", AIMessage(INVENTED))}

        update = grounding_check_node(state)

        self.assertFalse(update["answer_grounded"])
        self.assertEqual(UNGROUNDED_NEXT, route_from_grounding(update))

    def test_an_answer_from_data_is_released_with_its_unverified_figures(self) -> None:
        state = {
            "messages": deposits_turn_then(
                "and loans?",
                tool("get_metric_totals", LOANS),
                AIMessage("Total loans are Rs. 390,235,789.80, which is 82.2% of deposits."),
            )
        }

        update = grounding_check_node(state)

        self.assertTrue(update["answer_grounded"])
        self.assertEqual(["82.2"], update["unverified_figures"])  # computed: listed, not blocked
        self.assertEqual(GROUNDED_NEXT, route_from_grounding(update))

    def test_a_withheld_turn_is_not_kept_in_memory(self) -> None:
        messages = deposits_turn_then("and loans?", AIMessage(INVENTED))
        state = {"messages": messages, "answer_grounded": False}

        with patch("app.agent.nodes.save_memory_node.RedisShortTermMemory") as memory:
            save_memory_node(state, {"configurable": {"thread_id": "t"}})

        saved = memory.return_value.save.call_args.args[1]
        self.assertEqual(messages[:3], saved)


class ExecutorCallTests(unittest.TestCase):
    def prepare(self, messages: list, question: str = "and loans?"):
        state = {"messages": messages, "user_context": None, "user_input": question}
        with patch("app.agent.executor_call.LLMService"):
            return prepare_executor_call(state, "PROMPT", (), primary_timeout=45.0)

    def test_the_first_call_of_a_question_must_use_a_tool(self) -> None:
        call = self.prepare(deposits_turn_then("and loans?"))

        self.assertEqual({"tool_choice": REQUIRED_TOOL_CHOICE}, call.options)

    def test_the_answer_call_after_data_is_free(self) -> None:
        call = self.prepare(deposits_turn_then("and loans?", tool("get_metric_totals", LOANS)))

        self.assertEqual({}, call.options)

    def test_nepali_dates_of_the_question_reach_the_prompt(self) -> None:
        question = "What were total deposits on 2082 Ashadh 31?"
        call = self.prepare([HumanMessage(question)], question)

        self.assertIn("2082-03-31", call.messages[0].content)
        self.assertTrue(call.messages[0].content.startswith("PROMPT"))

    def test_the_timeout_is_passed_to_the_model_service(self) -> None:
        with patch("app.agent.executor_call.LLMService") as service:
            prepare_executor_call({"messages": []}, "PROMPT", (), primary_timeout=45.0)

        service.assert_called_once_with(primary_timeout=45.0)


class GraphGroundingTests(unittest.TestCase):
    """The whole graph: an executor that answers from memory gets no answer through."""

    @patch("app.agent.nodes.save_memory_node.RedisShortTermMemory")
    @patch("app.agent.nodes.load_memory_node.RedisShortTermMemory")
    @patch("app.agent.executor_call.LLMService")
    @patch("app.agent.nodes.security_node.SecurityPipeline")
    @patch("app.agent.nodes.intent_classifier_node._get_classifier_client")
    def test_an_invented_answer_ends_with_the_apology(
        self, classifier, pipeline, llm_service, load_memory, _save_memory
    ) -> None:
        load_memory.return_value.load.return_value = []
        pipeline.return_value.process.return_value = MagicMock(sanitized_input="and loans?")
        classifier.return_value.invoke.return_value = AIMessage(
            content='{"route": "balance_executor", "is_answerable": true, "suggested_chart": "none"}'
        )
        llm_service.return_value.invoke.return_value = AIMessage(INVENTED)  # ignores tool_choice

        result = build_graph().invoke(
            {"user_input": "and loans?"}, config={"configurable": {"thread_id": "t"}}
        )

        self.assertNotIn("289,456,789.12", result["final_output"])
        self.assertFalse(result["answer_grounded"])
        options = llm_service.return_value.invoke.call_args.kwargs
        self.assertEqual(REQUIRED_TOOL_CHOICE, options["tool_choice"])


if __name__ == "__main__":
    unittest.main()
