import json
from typing import Any, Dict, Optional
import urllib.error
import urllib.request
from app.llm.base import LLMClient
from app.llm.models import LLMResponse, LLMServiceException


class GroqLLMClient(LLMClient):
    """Groq API LLM Client implementation."""

    PROVIDER_NAME: str = "groq"
    DEFAULT_ENDPOINT: str = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "llama-3.3-70b-versatile",
        endpoint: Optional[str] = None,
        timeout_seconds: int = 60,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.endpoint = endpoint or self.DEFAULT_ENDPOINT
        self.timeout_seconds = timeout_seconds

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMServiceException("Groq API key is missing or unconfigured.")

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            req = urllib.request.Request(
                self.endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw_data = json.loads(resp.read().decode("utf-8"))
                choice = raw_data.get("choices", [{}])[0]
                message = choice.get("message", {})
                content = message.get("content", "").strip()
                finish_reason = choice.get("finish_reason")
                usage = raw_data.get("usage", {})

                return LLMResponse(
                    content=content,
                    provider=self.PROVIDER_NAME,
                    model_name=self.model_name,
                    input_tokens=usage.get("prompt_tokens", 0),
                    output_tokens=usage.get("completion_tokens", 0),
                    finish_reason=finish_reason,
                    raw_response=raw_data,
                )
        except urllib.error.HTTPError as e:
            err_msg = e.read().decode("utf-8") if e.fp else str(e)
            raise LLMServiceException(
                f"Groq API HTTP Error ({e.code}): {err_msg}"
            ) from e
        except Exception as e:
            raise LLMServiceException(f"Groq API connection error: {e}") from e
