"""Factory for provider-specific LangChain chat models, with client caching.

Maps a provider name from configuration to a concrete ``BaseChatModel``: ``groq``, ``openai``,
``gemini``, ``self_hosted`` (OpenAI-compatible server such as vLLM; the ``/chat/completions``
suffix is stripped from the endpoint) and ``openrouter``. Provider packages are imported lazily so
only the one in use must be installed. An unknown provider raises ``ValueError``. Instances are
memoized with ``lru_cache`` keyed on all arguments, so the same configuration reuses one client.
Business logic calls only ``LLMFactory.create_client``, keeping it provider-agnostic.

Depends on:
    - ``langchain_core``: ``BaseChatModel`` return type.
    - ``langchain_groq``, ``langchain_openai``, ``langchain_google_genai``: provider clients,
      imported lazily per provider.

Used by:
    - ``app.llm.service``: builds the primary and secondary clients.
    - ``app.agent.nodes.intent_classifier_node``: creates the classifier model.

Notes:
    - The API key is part of the cache key (kept in memory only); it is never logged here.
    - ``self_hosted`` falls back to a localhost endpoint and a dummy key when none is configured.
"""

from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel


@lru_cache(maxsize=20)
def _get_cached_client(
    provider: str,
    model_name: str,
    api_key: str,
    endpoint: str | None = None,
    temperature: float = 0.0,
    streaming: bool = False,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> BaseChatModel:
    """Build and memoize a chat model for the given provider and settings.

    Raises:
        ValueError: If ``provider`` is not supported.
    """
    provider = provider.lower()

    # Common kwargs for resilience & performance
    common_kwargs = {
        "temperature": temperature,
        "streaming": streaming,
    }
    if timeout is not None:
        common_kwargs["timeout"] = timeout
    if max_retries is not None:
        common_kwargs["max_retries"] = max_retries

    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            api_key=api_key,
            model_name=model_name,
            **common_kwargs,
        )

    elif provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            api_key=api_key,
            model=model_name,
            base_url=endpoint,
            **common_kwargs,
        )

    elif provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            api_key=api_key,
            model=model_name,
            **common_kwargs,
        )

    elif provider == "self_hosted":
        from langchain_openai import ChatOpenAI

        # For self-hosted API (vLLM, LocalAI, etc) use ChatOpenAI as a generic wrapper
        # ensure endpoint is provided for self_hosted
        if not endpoint:
            endpoint = "http://localhost:8000/v1"

        # OpenAI client requires base_url to point to the base path, not the /chat/completions suffix
        clean_endpoint = endpoint.rstrip("/")
        clean_endpoint = clean_endpoint.removesuffix(
            "/chat/completions"
        )  # remove /chat/completions

        return ChatOpenAI(
            api_key=api_key or "sk-dummy",
            model=model_name,
            base_url=clean_endpoint,
            **common_kwargs,
        )

    elif provider == "openrouter":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            api_key=api_key,
            model=model_name,
            base_url="https://openrouter.ai/api/v1",
            default_headers={
                "HTTP-Referer": "https://infinity-ai.local",
                "X-Title": "Infinity AI Enterprise",
            },
            **common_kwargs,
        )

    else:
        raise ValueError(f"Unsupported LLM provider: {provider}")


class LLMFactory:
    """Factory for creating native LangChain BaseChatModel instances with resilience parameters."""

    @staticmethod
    def create_client(
        provider: str,
        model_name: str,
        api_key: str,
        endpoint: str | None = None,
        temperature: float = 0.0,
        streaming: bool = False,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> BaseChatModel:
        """Return a (cached) chat model for ``provider``.

        Args:
            provider: One of groq, openai, gemini, self_hosted, openrouter (case-insensitive).
            timeout: Per-request timeout in seconds, applied when not None.
            max_retries: Provider-level network retries, applied when not None.

        Raises:
            ValueError: If the provider is unsupported.
        """
        return _get_cached_client(
            provider,
            model_name,
            api_key,
            endpoint,
            temperature,
            streaming,
            timeout,
            max_retries,
        )
