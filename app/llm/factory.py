from functools import lru_cache
from langchain_core.language_models.chat_models import BaseChatModel

@lru_cache(maxsize=10)
def _get_cached_client(
    provider: str,
    model_name: str,
    api_key: str,
    endpoint: str | None = None,
    temperature: float = 0.0,
    streaming: bool = False,
) -> BaseChatModel:
    provider = provider.lower()

    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            api_key=api_key,
            model_name=model_name,
            temperature=temperature,
            streaming=streaming,
        )

    elif provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            api_key=api_key,
            model=model_name,
            temperature=temperature,
            base_url=endpoint,
            streaming=streaming,
        )

    elif provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            api_key=api_key,
            model=model_name,
            temperature=temperature,
            streaming=streaming,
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
            temperature=temperature,
            base_url=clean_endpoint,
            streaming=streaming,
        )

    elif provider == "openrouter":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            api_key=api_key,
            model=model_name,
            temperature=temperature,
            base_url="https://openrouter.ai/api/v1",
            streaming=streaming,
            default_headers={
                "HTTP-Referer": "https://infinity-ai.local",
                "X-Title": "Infinity AI Enterprise",
            },
        )

    else:
        raise ValueError(f"Unsupported LLM provider: {provider}")


class LLMFactory:
    """Factory for creating native LangChain BaseChatModel instances."""

    @staticmethod
    def create_client(
        provider: str,
        model_name: str,
        api_key: str,
        endpoint: str | None = None,
        temperature: float = 0.0,
        streaming: bool = False,
    ) -> BaseChatModel:
        return _get_cached_client(
            provider, model_name, api_key, endpoint, temperature, streaming
        )

