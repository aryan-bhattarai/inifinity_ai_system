"""Package for the replaceable LLM provider gateway.

``LLMFactory`` (factory.py) creates cached LangChain chat models for a configured provider
(groq, openai, gemini, self_hosted, openrouter). ``LLMService`` (service.py) wraps a primary and
a secondary client with timeouts, retries, a circuit breaker and failover so business logic never
depends on a specific provider. Provider, model, endpoint and timeouts come from settings.

Depends on:
    - ``app.llm.factory``: ``LLMFactory`` re-export.
    - ``app.llm.service``: ``LLMService`` re-export.

Used by:
    - Callers import ``app.llm.service`` and ``app.llm.factory`` directly; nothing imports the
      package-level names.
"""

from app.llm.factory import LLMFactory
from app.llm.service import LLMService

__all__ = [
    "LLMFactory",
    "LLMService",
]
