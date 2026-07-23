import json
import unittest
from unittest.mock import MagicMock, patch
from app.llm import (
    LLMClient,
    LLMFactory,
    LLMResponse,
    LLMService,
    LLMServiceException,
)
from app.llm.providers.gemini import GeminiLLMClient
from app.llm.providers.groq import GroqLLMClient
from app.llm.providers.openai import OpenAILLMClient
from app.llm.providers.self_hosted import SelfHostedLLMClient
from app.logger.base import Logger


class DummyMockLogger(Logger):
    """Mock logger for capturing log entries."""

    def __init__(self) -> None:
        self.logs = []

    def log(self, level: str, message: str, metadata=None) -> None:
        self.logs.append({"level": level, "message": message, "metadata": metadata})


class MockSuccessLLMClient(LLMClient):
    """Mock LLM client that returns successful response."""

    def __init__(self, provider_name: str = "mock_provider") -> None:
        self.provider_name = provider_name

    def generate(self, prompt: str, system_prompt=None, temperature=0.0, max_tokens=None) -> LLMResponse:
        return LLMResponse(
            content=f"Response to: {prompt}",
            provider=self.provider_name,
            model_name="mock-model-v1",
            input_tokens=10,
            output_tokens=20,
            finish_reason="stop",
        )


class MockFailingLLMClient(LLMClient):
    """Mock LLM client that always throws LLMServiceException."""

    def __init__(self, error_message: str = "Mock generation error") -> None:
        self.error_message = error_message

    def generate(self, prompt: str, system_prompt=None, temperature=0.0, max_tokens=None) -> LLMResponse:
        raise LLMServiceException(self.error_message)


class TestLLMModelsAndDTOs(unittest.TestCase):
    """Test suite for LLMResponse DTO and Exception objects."""

    def test_llm_response_dto(self) -> None:
        resp = LLMResponse(
            content="SELECT * FROM accounts;",
            provider="groq",
            model_name="llama-3.3-70b-versatile",
            input_tokens=25,
            output_tokens=15,
            finish_reason="stop",
            raw_response={"id": "chatcmpl-123"},
        )
        self.assertEqual(resp.content, "SELECT * FROM accounts;")
        self.assertEqual(resp.provider, "groq")
        self.assertEqual(resp.model_name, "llama-3.3-70b-versatile")
        self.assertEqual(resp.input_tokens, 25)
        self.assertEqual(resp.output_tokens, 15)
        self.assertEqual(resp.total_tokens, 40)
        self.assertEqual(resp.finish_reason, "stop")
        self.assertIsNotNone(resp.raw_response)


class TestLLMFactory(unittest.TestCase):
    """Test suite for LLMFactory pattern instantiations."""

    def test_create_groq_client(self) -> None:
        client = LLMFactory.create_client(provider="groq", model_name="llama-3.3-70b-versatile", api_key="gsk_test")
        self.assertIsInstance(client, GroqLLMClient)
        self.assertEqual(client.PROVIDER_NAME, "groq")

    def test_create_gemini_client(self) -> None:
        client = LLMFactory.create_client(provider="gemini", model_name="gemini-2.5-flash", api_key="test_key")
        self.assertIsInstance(client, GeminiLLMClient)
        self.assertEqual(client.PROVIDER_NAME, "gemini")

    def test_create_openai_client(self) -> None:
        client = LLMFactory.create_client(provider="openai", model_name="gpt-4o-mini", api_key="sk-test")
        self.assertIsInstance(client, OpenAILLMClient)
        self.assertEqual(client.PROVIDER_NAME, "openai")

    def test_create_self_hosted_client(self) -> None:
        client = LLMFactory.create_client(
            provider="self_hosted",
            model_name="local-llama-3",
            endpoint="http://localhost:8000/v1/chat/completions",
        )
        self.assertIsInstance(client, SelfHostedLLMClient)
        self.assertEqual(client.PROVIDER_NAME, "self_hosted")

    def test_create_unknown_provider_raises_exception(self) -> None:
        with self.assertRaises(LLMServiceException):
            LLMFactory.create_client(provider="unknown_provider", model_name="model_x")


class TestProviderClients(unittest.TestCase):
    """Test suite for concrete provider HTTP logic and error handling."""

    def test_groq_missing_api_key_raises_exception(self) -> None:
        client = GroqLLMClient(api_key="")
        with self.assertRaises(LLMServiceException):
            client.generate(prompt="Test prompt")

    def test_gemini_missing_api_key_raises_exception(self) -> None:
        client = GeminiLLMClient(api_key="")
        with self.assertRaises(LLMServiceException):
            client.generate(prompt="Test prompt")

    def test_openai_missing_api_key_raises_exception(self) -> None:
        client = OpenAILLMClient(api_key="")
        with self.assertRaises(LLMServiceException):
            client.generate(prompt="Test prompt")

    def test_provider_endpoint_consistency(self) -> None:
        c1 = GroqLLMClient(api_key="k", endpoint="https://custom.groq/v1")
        self.assertEqual(c1.endpoint, "https://custom.groq/v1")

        c2 = OpenAILLMClient(api_key="k", endpoint="https://custom.openai/v1")
        self.assertEqual(c2.endpoint, "https://custom.openai/v1")

        c3 = GeminiLLMClient(api_key="k", endpoint="https://custom.gemini/v1")
        self.assertEqual(c3.endpoint, "https://custom.gemini/v1")

        c4 = SelfHostedLLMClient(endpoint="http://localhost:11434/v1")
        self.assertEqual(c4.endpoint, "http://localhost:11434/v1/chat/completions")

    @patch("urllib.request.urlopen")
    def test_self_hosted_client_success(self, mock_urlopen) -> None:
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(
            {
                "choices": [
                    {
                        "message": {"content": "SELECT COUNT(*) FROM transactions;"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8},
            }
        ).encode("utf-8")
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        client = SelfHostedLLMClient(endpoint="http://localhost:8000/v1", model_name="qwen-2.5")
        res = client.generate(prompt="Count transactions", system_prompt="You are a SQL generator")

        self.assertEqual(res.content, "SELECT COUNT(*) FROM transactions;")
        self.assertEqual(res.provider, "self_hosted")
        self.assertEqual(res.model_name, "qwen-2.5")
        self.assertEqual(res.input_tokens, 12)
        self.assertEqual(res.output_tokens, 8)
        self.assertEqual(res.total_tokens, 20)


class TestLLMServiceGateway(unittest.TestCase):
    """Test suite for LLMService primary generation and secondary fallback."""

    def test_primary_client_success(self) -> None:
        primary = MockSuccessLLMClient(provider_name="primary_groq")
        secondary = MockSuccessLLMClient(provider_name="secondary_gemini")
        service = LLMService(primary_client=primary, secondary_client=secondary)

        res = service.generate("Hello world")
        self.assertEqual(res.content, "Response to: Hello world")
        self.assertEqual(res.provider, "primary_groq")

    def test_primary_fails_secondary_fallback_succeeds(self) -> None:
        logger = DummyMockLogger()
        primary = MockFailingLLMClient(error_message="Primary Groq rate limit exceeded 429")
        secondary = MockSuccessLLMClient(provider_name="secondary_gemini")
        service = LLMService(primary_client=primary, secondary_client=secondary, logger=logger)

        res = service.generate("Generate SQL query")
        self.assertEqual(res.provider, "secondary_gemini")
        self.assertEqual(len(logger.logs), 1)
        self.assertEqual(logger.logs[0]["level"], "WARNING")
        self.assertIn("secondary fallback", logger.logs[0]["message"])

    def test_both_primary_and_secondary_fail_raises_exception(self) -> None:
        logger = DummyMockLogger()
        primary = MockFailingLLMClient("Primary failed")
        secondary = MockFailingLLMClient("Secondary failed")
        service = LLMService(primary_client=primary, secondary_client=secondary, logger=logger)

        with self.assertRaises(LLMServiceException):
            service.generate("Generate report")

        self.assertEqual(len(logger.logs), 2)
        self.assertEqual(logger.logs[1]["level"], "ERROR")


if __name__ == "__main__":
    unittest.main()
