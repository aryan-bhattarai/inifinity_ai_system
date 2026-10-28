"""LangChain callback that records token usage and model name for every LLM call in a turn.

Sits beside the agent graph as a pure observer. ``UsageCallbackHandler`` is created once per
request, attached to the LangChain run config, and on every ``on_llm_end`` extracts the
provider-reported ``usage_metadata`` and the model name into an ``LLMCallUsage``. Collected calls
are exposed through the thread-safe ``calls`` property so the persistence node can price them.
Extraction failures are logged and swallowed: observing must never break an LLM call. If a
response has no usage metadata a zero-token record with ``usage_reported=False`` is stored.
Prompt or response text is never read or logged.

Depends on:
    - ``app.logger.base``: ``Logger`` interface for the injected logger.
    - ``app.logger.console``: default ``ConsoleLogger``.
    - ``app.usage.models``: ``LLMCallUsage`` and ``UNKNOWN_MODEL_NAME``.
    - ``langchain_core``: ``BaseCallbackHandler`` and ``LLMResult`` types.

Used by:
    - ``app.agent.turn_config``: attaches a handler to each turn's run config.
    - ``app.api.main``: creates a handler per request.
    - ``streamlit_app.py``: creates a handler for the Streamlit front end.
    - ``tests/test_usage_and_cost.py``, ``tests/test_tenancy.py``,
      ``tests/test_memory_isolation.py``: exercise it with fake LLM results.

Notes:
    - ``run_inline = True`` so usage is recorded before the next graph node starts.
    - Streaming merges chunk metadata by string concatenation, so model names can arrive
      repeated; ``_collapse_repeats`` undoes that.
"""

import threading
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.usage.models import UNKNOWN_MODEL_NAME, LLMCallUsage

MODEL_METADATA_KEYS = ("model_name", "model")


class UsageCallbackHandler(BaseCallbackHandler):
    """Collects provider-reported token usage and model name for every LLM call in a turn.

    One instance per request. It only observes; it never alters LLM behaviour.
    """

    # Run inline so usage is recorded before the next graph node starts.
    run_inline = True

    def __init__(self, logger: Logger | None = None) -> None:
        """Create an empty collector; ``logger`` defaults to a console logger."""
        self._calls: list[LLMCallUsage] = []
        self._lock = threading.Lock()
        self._logger = logger or ConsoleLogger("USAGE_CALLBACK")

    @property
    def calls(self) -> tuple[LLMCallUsage, ...]:
        """Snapshot of the usage records collected so far, in call order (thread-safe copy)."""
        with self._lock:
            return tuple(self._calls)

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        """Record usage for a finished LLM call; any extraction error is logged and ignored."""
        try:
            usage = self._extract_usage(response)
        except Exception as exc:  # observing must never break the LLM call
            self._logger.error("Failed to extract LLM usage", metadata={"error": str(exc)})
            return
        with self._lock:
            self._calls.append(usage)

    def _extract_usage(self, response: LLMResult) -> LLMCallUsage:
        message = self._first_message(response)
        usage_metadata = getattr(message, "usage_metadata", None) or {}
        model = self._extract_model(response, message)

        if not usage_metadata:
            self._logger.warning(
                "LLM response carried no usage metadata", metadata={"model": model}
            )
            return LLMCallUsage(model, 0, 0, usage_reported=False)

        return LLMCallUsage(
            model=model,
            input_tokens=int(usage_metadata.get("input_tokens", 0)),
            output_tokens=int(usage_metadata.get("output_tokens", 0)),
        )

    @staticmethod
    def _first_message(response: LLMResult) -> Any:
        if response.generations and response.generations[0]:
            return getattr(response.generations[0][0], "message", None)
        return None

    @staticmethod
    def _extract_model(response: LLMResult, message: Any) -> str:
        sources = (
            getattr(message, "response_metadata", None) or {},
            response.llm_output or {},
        )
        for source in sources:
            for key in MODEL_METADATA_KEYS:
                if source.get(key):
                    return UsageCallbackHandler._collapse_repeats(str(source[key]))
        return UNKNOWN_MODEL_NAME

    @staticmethod
    def _collapse_repeats(name: str) -> str:
        """Streaming merges chunk metadata by string concatenation ('mm' for 'm' sent twice)."""
        length = len(name)
        for period in range(1, length // 2 + 1):
            if length % period == 0 and name == name[:period] * (length // period):
                return name[:period]
        return name
