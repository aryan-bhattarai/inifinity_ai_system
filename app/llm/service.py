from typing import Optional
from app.config import get_settings
from app.llm.base import LLMClient
from app.llm.factory import LLMFactory
from app.llm.models import LLMResponse, LLMServiceException
from app.logger.base import Logger


class LLMService:
    """Enterprise LLM Service Gateway providing unified generation with failover support."""

    def __init__(
        self,
        primary_client: Optional[LLMClient] = None,
        secondary_client: Optional[LLMClient] = None,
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
                endpoint=self.settings.SELF_HOSTED_LLM_URL
                if self.settings.PRIMARY_LLM_PROVIDER.lower() in ("self_hosted", "self-hosted", "local")
                else None,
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
                    endpoint=self.settings.SELF_HOSTED_LLM_URL
                    if self.settings.SECONDARY_LLM_PROVIDER.lower() in ("self_hosted", "self-hosted", "local")
                    else None,
                )
            except Exception:
                self.secondary_client = None

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """Generate response via primary provider, automatically falling back to secondary on failure."""
        try:
            return self.primary_client.generate(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except Exception as primary_err:
            if self.logger:
                self.logger.warning(
                    f"Primary LLM provider failed: {primary_err}. Attempting secondary fallback...",
                    metadata={"primary_error": str(primary_err)},
                )

            if self.secondary_client:
                try:
                    return self.secondary_client.generate(
                        prompt=prompt,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                except Exception as secondary_err:
                    if self.logger:
                        self.logger.error(
                            f"Secondary LLM provider fallback also failed: {secondary_err}",
                            metadata={"secondary_error": str(secondary_err)},
                        )
                    raise LLMServiceException(
                        f"All LLM providers failed. Primary: '{primary_err}' | Secondary: '{secondary_err}'"
                    ) from secondary_err

            raise LLMServiceException(
                f"Primary LLM provider failed and no fallback secondary client available: {primary_err}"
            ) from primary_err
