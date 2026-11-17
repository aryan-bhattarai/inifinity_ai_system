"""Tests for the fixed replies of ``app.agent.nodes.conversational_node``."""

import unittest

from app.agent.nodes.conversational_node import conversational_node
from app.metric_definitions import get_metric_catalog
from app.prompts.conversational_prompts import (
    CONVERSATION_DENIAL,
    CONVERSATIONAL_GREETING,
    CONVERSATIONAL_IDENTITY,
)


def reply(question: str) -> str:
    return conversational_node({"user_input": question})["final_output"]


class ConversationalNodeTests(unittest.TestCase):
    def test_capability_questions_list_every_metric(self) -> None:
        for question in ("What can you help me with?", "what can you do", "How can you help?"):
            with self.subTest(question):
                answer = reply(question)
                for name in get_metric_catalog().names:
                    self.assertIn(name, answer)

    def test_identity_greeting_and_other_chat_keep_their_replies(self) -> None:
        self.assertEqual(CONVERSATIONAL_IDENTITY, reply("Who are you?"))
        self.assertEqual(CONVERSATIONAL_GREETING, reply("hello"))
        self.assertEqual(CONVERSATION_DENIAL, reply("tell me a joke"))


if __name__ == "__main__":
    unittest.main()
