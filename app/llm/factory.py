from typing import Optional
from app.llm.base import LLMClient
from app.llm.models import LLMServiceException
from app.llm.providers.gemini import GeminiLLMClient
from app.llm.providers.groq import GroqLLMClient
from app.llm.providers.openai import OpenAILLMClient
from app.llm.providers.self_hosted import SelfHostedLLMClient


class LLMFactory:
    """Factory for creating LLMClient provider instances based on provider configuration."""

    @staticmethod
    def create_client(
        provider: str,
        model_name: str,
        api_key: str = "",
        endpoint: Optional[str] = None,
        timeout_seconds: int = 60,
    ) -> LLMClient:
        """Create and return an LLMClient instance for the specified provider."""
        provider_clean = (provider or "").strip().lower()

        if provider_clean == "groq":
            return GroqLLMClient(
                api_key=api_key,
                model_name=model_name or "llama-3.3-70b-versatile",
                endpoint=endpoint,
                timeout_seconds=timeout_seconds,
            )

        if provider_clean == "gemini":
            return GeminiLLMClient(
                api_key=api_key,
                model_name=model_name or "gemini-2.5-flash",
                endpoint=endpoint,
                timeout_seconds=timeout_seconds,
            )

        if provider_clean == "openai":
            return OpenAILLMClient(
                api_key=api_key,
                model_name=model_name or "gpt-4o-mini",
                endpoint=endpoint,
                timeout_seconds=timeout_seconds,
            )

        if provider_clean in ("self_hosted", "self-hosted", "local", "vllm", "ollama"):
            return SelfHostedLLMClient(
                api_key=api_key,
                model_name=model_name or "self-hosted-model",
                endpoint=endpoint,
                timeout_seconds=timeout_seconds,
            )

        raise LLMServiceException(
            f"Unsupported or unknown LLM provider: '{provider}'. "
            "Supported providers: 'groq', 'gemini', 'openai', 'self_hosted'."
        )
