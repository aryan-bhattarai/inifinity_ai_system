import json
from typing import Any, Dict, Optional
import urllib.error
import urllib.request
from app.llm.base import LLMClient
from app.llm.models import LLMResponse, LLMServiceException


class SelfHostedLLMClient(LLMClient):
    """Client for self-hosted or local LLM servers (vLLM, Ollama, LocalAI, TGI, OpenAI-compatible REST API)."""

    PROVIDER_NAME: str = "self_hosted"
    DEFAULT_ENDPOINT: str = "http://localhost:8000/v1/chat/completions"

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "self-hosted-model",
        endpoint: Optional[str] = None,
        timeout_seconds: int = 60,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.endpoint = self._normalize_endpoint(endpoint or self.DEFAULT_ENDPOINT)
        self.timeout_seconds = timeout_seconds

    def _normalize_endpoint(self, url: str) -> str:
        clean = url.rstrip("/")
        if not clean.endswith("/chat/completions"):
            clean = f"{clean}/chat/completions"
        return clean

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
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

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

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
                f"Self-hosted LLM HTTP Error ({e.code}): {err_msg}"
            ) from e
        except Exception as e:
            raise LLMServiceException(
                f"Self-hosted LLM connection error: {e}"
            ) from e
