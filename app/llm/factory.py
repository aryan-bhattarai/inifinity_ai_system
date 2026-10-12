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

