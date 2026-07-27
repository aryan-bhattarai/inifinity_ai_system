from typing import Optional, List, Any
from langchain_core.messages import BaseMessage
from langchain_core.language_models.chat_models import BaseChatModel
from app.config import get_settings
from app.llm.factory import LLMFactory
from app.logger.base import Logger


class LLMService:
    """Enterprise LLM Service Gateway providing unified generation with failover support."""

    def __init__(
        self,
        primary_client: Optional[BaseChatModel] = None,
        secondary_client: Optional[BaseChatModel] = None,
        logger: Optional[Logger] = None,
    ) -> None:
        self.settings = get_settings()
        self.logger = logger

        # Use injected primary client or create via factory from settings
        if primary_client:
            self.primary_client = primary_client
        else:
            self.primary_client = LLMFactory.create_client(
                provider=self.settings.PRIMARY_LLM_PROVIDER,
                model_name=self.settings.PRIMARY_LLM_MODEL,
                api_key=self.settings.PRIMARY_LLM_API_KEY,
                endpoint=self.settings.PRIMARY_LLM_ENDPOINT,
            )

        # Use injected secondary client or create via factory from settings
        if secondary_client:
            self.secondary_client = secondary_client
        else:
            try:
                self.secondary_client = LLMFactory.create_client(
                    provider=self.settings.SECONDARY_LLM_PROVIDER,
                    model_name=self.settings.SECONDARY_LLM_MODEL,
                    api_key=self.settings.SECONDARY_LLM_API_KEY,
                    endpoint=self.settings.SECONDARY_LLM_ENDPOINT,
                )
            except Exception:
                self.secondary_client = None

    def bind_tools(self, tools: List[Any], tool_choice: Optional[str] = None) -> None:
        """Bind LangChain tools to the underlying LLM clients."""
        kwargs = {}
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
            
        if self.primary_client:
            self.primary_client = self.primary_client.bind_tools(tools, **kwargs)
        if self.secondary_client:
            self.secondary_client = self.secondary_client.bind_tools(tools, **kwargs)

    def invoke(
        self,
        messages: List[BaseMessage],
    ) -> BaseMessage:
        """Generate response via primary provider, automatically falling back to secondary on failure."""
        try:
            return self.primary_client.invoke(messages)
        except Exception as primary_err:
            if self.logger:
                self.logger.warning(
                    f"Primary LLM provider failed: {primary_err}. Attempting secondary fallback...",
                    metadata={"primary_error": str(primary_err)},
                )

            if self.secondary_client:
                try:
                    return self.secondary_client.invoke(messages)
                except Exception as secondary_err:
                    if self.logger:
                        self.logger.error(
                            f"Secondary LLM provider fallback also failed: {secondary_err}",
                            metadata={"secondary_error": str(secondary_err)},
                        )
                    raise RuntimeError(
                        f"All LLM providers failed. Primary: '{primary_err}' | Secondary: '{secondary_err}'"
                    ) from secondary_err

            raise RuntimeError(
                f"Primary LLM provider failed and no fallback secondary client available: {primary_err}"
            ) from primary_err
