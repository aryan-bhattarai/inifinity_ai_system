"""Tests that a chat message is bounded before anything else sees it.

Production modules under test: ``app.api.models.ChatRequest`` (trimmed, non-empty, at most
``MAX_CHAT_MESSAGE_CHARS``), ``app.api.main`` (HTTP 422 on the chat route, before any Guard or
model call) and ``scripts.demo_api_client._detail_of`` (a 422 shown as readable text).
"""

import unittest
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.models import ChatRequest
from app.config import get_settings
from app.services.user_service import UserContext
from scripts.demo_api_client import _detail_of

LIMIT = get_settings().MAX_CHAT_MESSAGE_CHARS


class ChatRequestModelTests(unittest.TestCase):
    def test_the_message_is_trimmed(self) -> None:
        self.assertEqual(
            "What is my balance?", ChatRequest(message="  What is my balance?\n").message
        )

    def test_empty_and_blank_messages_are_refused(self) -> None:
        for message in ("", "   ", "\n\t"):
            with self.subTest(repr(message)), self.assertRaises(ValidationError):
                ChatRequest(message=message)

    def test_the_length_limit_applies_after_trimming(self) -> None:
        self.assertEqual(LIMIT, len(ChatRequest(message=" " + "a" * LIMIT + " ").message))
        with self.assertRaises(ValidationError):
            ChatRequest(message="a" * (LIMIT + 1))


class ChatRouteTests(unittest.TestCase):
    """The chat route answers 422 and never builds the agent graph for a bad message."""

    def setUp(self) -> None:
        from app.api import main
        from app.api.rate_limit import enforce_rate_limit

        user = UserContext(user_id="u", full_name="U", allowed_branches=("001",), client_id="demo")
        main.app.dependency_overrides[enforce_rate_limit] = lambda: user
        self.addCleanup(main.app.dependency_overrides.clear)
        self.main = main
        self.client = TestClient(main.app)

    def test_empty_and_oversized_messages_get_422_without_reaching_the_agent(self) -> None:
        with patch.object(self.main, "graph", MagicMock()) as graph:
            for message in ("   ", "x" * (LIMIT + 1)):
                with self.subTest(len(message)):
                    response = self.client.post("/api/chat/stream", json={"message": message})
                    self.assertEqual(422, response.status_code)
        self.assertEqual([], graph.mock_calls)


class DemoClientDetailTests(unittest.TestCase):
    def test_a_validation_error_is_shown_as_its_message(self) -> None:
        body = {"detail": [{"msg": f"Value error, The message is longer than {LIMIT} characters."}]}
        response = httpx.Response(422, json=body)

        self.assertEqual(f"The message is longer than {LIMIT} characters.", _detail_of(response))


if __name__ == "__main__":
    unittest.main()
