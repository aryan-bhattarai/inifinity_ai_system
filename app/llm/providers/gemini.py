import json
from typing import Any, Dict, Optional
import urllib.error
import urllib.request
from app.llm.base import LLMClient
from app.llm.models import LLMResponse, LLMServiceException


class GeminiLLMClient(LLMClient):
    """Google Gemini API LLM Client implementation."""

    PROVIDER_NAME: str = "gemini"
    DEFAULT_ENDPOINT: str = (
        "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    )

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "gemini-2.5-flash",
        endpoint: Optional[str] = None,
        timeout_seconds: int = 60,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.endpoint = endpoint or self.DEFAULT_ENDPOINT.format(model=self.model_name)
        self.timeout_seconds = timeout_seconds

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMServiceException("Gemini API key is missing or unconfigured.")

        url = (
            f"{self.endpoint}?key={self.api_key}"
            if "?" not in self.endpoint
            else f"{self.endpoint}&key={self.api_key}"
        )

        contents = []
        if system_prompt:
            contents.append(
                {"role": "user", "parts": [{"text": f"System Instruction: {system_prompt}"}]}
            )
        contents.append({"role": "user", "parts": [{"text": prompt}]})

        generation_config: Dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            generation_config["maxOutputTokens"] = max_tokens

        payload = {
            "contents": contents,
            "generationConfig": generation_config,
        }

        headers = {"Content-Type": "application/json"}

        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw_data = json.loads(resp.read().decode("utf-8"))
                candidates = raw_data.get("candidates", [{}])
                candidate = candidates[0] if candidates else {}
                content_obj = candidate.get("content", {})
                parts = content_obj.get("parts", [{}])
                content = parts[0].get("text", "").strip() if parts else ""
                finish_reason = candidate.get("finishReason")
                usage = raw_data.get("usageMetadata", {})

                return LLMResponse(
                    content=content,
                    provider=self.PROVIDER_NAME,
                    model_name=self.model_name,
                    input_tokens=usage.get("promptTokenCount", 0),
                    output_tokens=usage.get("candidatesTokenCount", 0),
                    finish_reason=finish_reason,
                    raw_response=raw_data,
                )
        except urllib.error.HTTPError as e:
            err_msg = e.read().decode("utf-8") if e.fp else str(e)
            raise LLMServiceException(
                f"Gemini API HTTP Error ({e.code}): {err_msg}"
            ) from e
        except Exception as e:
            raise LLMServiceException(f"Gemini API connection error: {e}") from e
