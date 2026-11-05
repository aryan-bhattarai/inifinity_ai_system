"""Tests for the scope policy and the friendlier scope guard reply.

Depends on:
    - ``app.agent.scope_policy``: ``is_institution_metric_question`` and ``apply_scope_policy``.
    - ``app.agent.nodes.intent_classifier_node``: the policy is applied to the parsed answer.
    - ``app.prompts.scope_guard_response``: the reply texts.
"""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage

from app.agent.nodes import intent_classifier_node as classifier_module
from app.agent.scope_policy import apply_scope_policy, is_institution_metric_question
from app.prompts.scope_guard_response import (
    SUGGESTED_QUESTIONS,
    UNMATCHED_CATEGORY,
    get_scope_guard_response,
)

INSTITUTION_QUESTIONS = (
    "what is my equity",
    "What is my total balance?",
    "what are my total deposits",
    "what is my share capital",
    "what is my net worth",
    "How much profit did we make?",
    "show me our total loans",
)
INDIVIDUAL_OR_OUT_OF_SCOPE_QUESTIONS = (
    "Who are our top 10 depositors?",
    "Which member withdrew the most money this month?",
    "Which loans are overdue?",
    "What is the loan schedule of this borrower?",
    "Which customers have expired KYC documents?",
    "What is the balance of account 1234567890?",
    "What is the interest rate on fixed deposits?",
    "Hello there",
)


class ScopePolicyTest(unittest.TestCase):
    def test_questions_about_the_institutions_figures_are_recognised(self) -> None:
        for question in INSTITUTION_QUESTIONS:
            with self.subTest(question=question):
                self.assertTrue(is_institution_metric_question(question))

    def test_individual_and_out_of_scope_questions_are_not(self) -> None:
        for question in INDIVIDUAL_OR_OUT_OF_SCOPE_QUESTIONS:
            with self.subTest(question=question):
                self.assertFalse(is_institution_metric_question(question))

    def test_a_wrong_scope_guard_route_is_changed_to_the_balance_executor(self) -> None:
        wrong = {"route": "scope_guard", "is_answerable": False, "suggested_chart": "none"}

        fixed = apply_scope_policy(wrong, "what is my equity")

        self.assertEqual("balance_executor", fixed["route"])
        self.assertTrue(fixed["is_answerable"])
        self.assertEqual("scope_guard", wrong["route"])  # the input is not modified

    def test_a_correct_scope_guard_route_is_kept(self) -> None:
        right = {"route": "scope_guard", "is_answerable": False, "suggested_chart": "none"}

        self.assertEqual(right, apply_scope_policy(right, "Who are our top 10 depositors?"))

    def test_other_routes_are_never_touched(self) -> None:
        trend = {"route": "trend_executor", "is_answerable": True, "suggested_chart": "line"}

        self.assertEqual(trend, apply_scope_policy(trend, "what is my equity"))


class ClassifierAppliesPolicyTest(unittest.TestCase):
    def _classify(self, question: str, reply: str) -> dict:
        client = MagicMock()
        client.invoke.return_value = AIMessage(content=reply)
        client.ainvoke = AsyncMock(return_value=AIMessage(content=reply))
        state = {"messages": [HumanMessage(content=question)], "user_input": question}
        with patch.object(classifier_module, "_get_classifier_client", return_value=client):
            sync_result = classifier_module.intent_classifier_node(state)
            async_result = asyncio.run(classifier_module.async_intent_classifier_node(state))
        self.assertEqual(sync_result, async_result)
        return sync_result

    def test_my_equity_is_answered_even_when_the_model_says_scope_guard(self) -> None:
        result = self._classify(
            "what is my equity",
            '{"route": "scope_guard", "is_answerable": false, "suggested_chart": "none"}',
        )

        self.assertEqual("balance_executor", result["route"])
        self.assertTrue(result["is_answerable"])

    def test_a_question_about_depositors_still_goes_to_the_scope_guard(self) -> None:
        result = self._classify(
            "Who are our top 10 depositors?",
            '{"route": "scope_guard", "is_answerable": false, "suggested_chart": "none"}',
        )

        self.assertEqual("scope_guard", result["route"])


class ScopeGuardReplyTest(unittest.TestCase):
    def test_the_unmatched_reply_offers_questions_and_never_says_unsupported_topic(self) -> None:
        reply = get_scope_guard_response(UNMATCHED_CATEGORY, "anything")

        self.assertNotIn("Unsupported", reply)
        self.assertNotIn("anything", reply)
        for question in SUGGESTED_QUESTIONS:
            self.assertIn(question, reply)

    def test_a_known_category_is_named_and_suggestions_are_offered(self) -> None:
        reply = get_scope_guard_response("Transactions", "transaction-level data")

        self.assertIn("**Transactions**", reply)
        self.assertIn("transaction-level data", reply)
        self.assertIn(SUGGESTED_QUESTIONS[0], reply)


if __name__ == "__main__":
    unittest.main()
