"""LLM service gateway: unified generation and streaming with timeout, circuit breaker and failover.

``LLMService`` is the single entry point agent nodes use to call a language model. It holds a
primary and an optional secondary ``BaseChatModel`` (built through ``LLMFactory`` from external
settings, or injected for tests) and offers ``invoke``, ``ainvoke``, ``stream``, ``astream`` and
``bind_tools``. On a primary error or timeout it fails over to the secondary provider; if both
fail it raises ``RuntimeError``. Async calls enforce ``asyncio.wait_for`` timeouts. A circuit
breaker counts consecutive primary failures and, once the configured threshold is reached, routes
calls straight to the secondary until the cooldown elapses; the next call is then a canary trial
and a success resets the breaker. Streaming only fails over if the primary failed before yielding
any chunk; a mid-stream error is re-raised. ``_normalize_config`` makes sure a
``presenter_callback`` from the run config is registered as a callback.

Depends on:
    - ``app.config``: ``get_settings`` for providers, models, timeouts, retries and breaker limits.
    - ``app.llm.factory``: ``LLMFactory`` to create the clients.
    - ``app.logger.base``: ``Logger`` interface.
    - ``app.logger.console``: default ``ConsoleLogger``.
    - ``langchain_core``: chat model, message and runnable config types.

Used by:
    - ``app.agent.nodes`` executors (anomaly, balance, comparison, date_resolver, ratio,
      report_orchestrator, trend, validation): call the model through it.
    - ``tests/test_llm_service.py``: failover and circuit breaker tests with fake clients.

Notes:
    - Circuit breaker state is class-level and shared by all instances in the process; it tracks
      the primary provider only and is not guarded by a lock.
    - Messages and responses are not logged; only error text and durations are.
    - The sync ``invoke`` relies on the client's own timeout (set at creation), not on
      ``asyncio.wait_for``.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, BaseMessageChunk
from langchain_core.runnables import RunnableConfig

from app.config import get_settings
from app.llm.factory import LLMFactory
from app.logger.base import Logger
from app.logger.console import ConsoleLogger


class LLMService:
    """Gateway over a primary and secondary chat model with timeouts, circuit breaker and failover.

    The circuit breaker counters are class attributes shared by every instance.
    """

    # Shared Circuit Breaker state across all service instances
    _primary_failure_count: int = 0
    _primary_last_failure_time: float = 0.0

    def __init__(
        self,
        primary_client: BaseChatModel | None = None,
        secondary_client: BaseChatModel | None = None,
        logger: Logger | None = None,
        primary_timeout: float | None = None,
        secondary_timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        """Create the service.

        Args:
            primary_client: Injected primary model; built from settings when omitted.
            secondary_client: Injected fallback model; built from settings when omitted. If none
                is configured or its creation fails, a warning is logged and no fallback is
                available.
            logger: Logger to use; defaults to a console logger.
            primary_timeout: Seconds before a primary async call is abandoned; settings default.
            secondary_timeout: Seconds before a secondary async call is abandoned; settings default.
            max_retries: Provider-level retries passed to the clients; settings default.
        """
        self.settings = get_settings()
        self.logger = logger or ConsoleLogger(name="LLM_Service")

        self.primary_timeout = (
            primary_timeout if primary_timeout is not None else self.settings.PRIMARY_LLM_TIMEOUT
        )
        self.secondary_timeout = (
            secondary_timeout
            if secondary_timeout is not None
            else self.settings.SECONDARY_LLM_TIMEOUT
        )
        self.max_retries = max_retries if max_retries is not None else self.settings.LLM_MAX_RETRIES
        self.circuit_breaker_failures = self.settings.LLM_CIRCUIT_BREAKER_FAILURES
        self.circuit_breaker_cooldown = self.settings.LLM_CIRCUIT_BREAKER_COOLDOWN

        # Initialize primary client
        if primary_client:
            self.primary_client = primary_client
        else:
            self.primary_client = LLMFactory.create_client(
                provider=self.settings.PRIMARY_LLM_PROVIDER,
                model_name=self.settings.PRIMARY_LLM_MODEL,
                api_key=self.settings.PRIMARY_LLM_API_KEY,
                endpoint=self.settings.PRIMARY_LLM_ENDPOINT,
                streaming=True,
                timeout=self.primary_timeout,
                max_retries=self.max_retries,
            )

        # Initialize secondary client with failover protection
        if secondary_client:
            self.secondary_client = secondary_client
        elif not (self.settings.SECONDARY_LLM_PROVIDER and self.settings.SECONDARY_LLM_MODEL):
            self.logger.warning(
                "No secondary LLM is configured (SECONDARY_LLM_PROVIDER/SECONDARY_LLM_MODEL): "
                "a primary failure or timeout ends the request."
            )
            self.secondary_client = None
        else:
            try:
                self.secondary_client = LLMFactory.create_client(
                    provider=self.settings.SECONDARY_LLM_PROVIDER,
                    model_name=self.settings.SECONDARY_LLM_MODEL,
                    api_key=self.settings.SECONDARY_LLM_API_KEY,
                    endpoint=self.settings.SECONDARY_LLM_ENDPOINT,
                    streaming=True,
                    timeout=self.secondary_timeout,
                    max_retries=self.max_retries,
                )
            except Exception as e:
                self.logger.warning(
                    f"Secondary LLM client initialization failed: {e}. Fallback unavailable.",
                    metadata={"error": str(e)},
                )
                self.secondary_client = None

    # --- Circuit Breaker Utilities ---

    @classmethod
    def is_primary_circuit_open(cls, threshold: int = 3, cooldown: float = 60.0) -> bool:
        """Returns True if the primary provider has had consecutive failures and is in cooldown."""
        if cls._primary_failure_count >= threshold:
            elapsed = time.time() - cls._primary_last_failure_time
            if elapsed < cooldown:
                return True
            # Cooldown expired: canary trial (HALF-OPEN)
        return False

    @classmethod
    def record_primary_success(cls) -> None:
        """Resets the circuit breaker upon successful primary generation."""
        cls._primary_failure_count = 0
        cls._primary_last_failure_time = 0.0

    @classmethod
    def record_primary_failure(cls) -> None:
        """Increments primary failure counter and updates failure timestamp."""
        cls._primary_failure_count += 1
        cls._primary_last_failure_time = time.time()

    @classmethod
    def reset_circuit_breaker(cls) -> None:
        """Explicitly resets circuit breaker state (useful for testing)."""
        cls._primary_failure_count = 0
        cls._primary_last_failure_time = 0.0

    # --- Tool Binding ---

    def bind_tools(self, tools: list[Any], tool_choice: str | None = None) -> None:
        """Bind LangChain tools to both primary and secondary LLM clients."""
        kwargs = {}
        if tool_choice:
            kwargs["tool_choice"] = tool_choice

        if self.primary_client:
            self.primary_client = self.primary_client.bind_tools(tools, **kwargs)
        if self.secondary_client:
            self.secondary_client = self.secondary_client.bind_tools(tools, **kwargs)

    @staticmethod
    def _normalize_config(config: RunnableConfig | None) -> RunnableConfig | None:
        """Normalizes config to ensure custom callbacks (like StreamlitTokenHandler) are registered."""
        if not config:
            return config
        configurable = config.get("configurable", {})
        cb = configurable.get("presenter_callback")
        if cb:
            raw_cbs = config.get("callbacks")
            if raw_cbs is None:
                return {**config, "callbacks": [cb]}
            elif isinstance(raw_cbs, list):
                if cb not in raw_cbs:
                    return {**config, "callbacks": [*raw_cbs, cb]}
            elif hasattr(raw_cbs, "add_handler"):
                handlers = getattr(raw_cbs, "handlers", [])
                if cb not in handlers:
                    raw_cbs.add_handler(cb)
                return config
            else:
                try:
                    callbacks = list(raw_cbs)
                    if cb not in callbacks:
                        callbacks.append(cb)
                        return {**config, "callbacks": callbacks}
                except TypeError:
                    pass
        return config

    # --- Synchronous Invocation ---

    def invoke(
        self,
        messages: list[BaseMessage],
        config: RunnableConfig | None = None,
        **kwargs: Any,
    ) -> BaseMessage:
        """Generate response via primary provider with fast-failover on timeout or error."""
        config = self._normalize_config(config)
        circuit_open = self.is_primary_circuit_open(
            self.circuit_breaker_failures, self.circuit_breaker_cooldown
        )

        if circuit_open and self.secondary_client:
            self.logger.warning(
                "Primary provider circuit is OPEN. Routing directly to secondary provider.",
                metadata={"consecutive_failures": self._primary_failure_count},
            )
            return self._invoke_secondary(messages, config, **kwargs)

        try:
            start_t = time.perf_counter()
            response = self.primary_client.invoke(messages, config=config, **kwargs)
            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            self.record_primary_success()
            self.logger.debug(
                f"Primary LLM completed in {elapsed_ms:.1f}ms",
                metadata={"duration_ms": elapsed_ms},
            )
            return response

        except Exception as primary_err:
            self.record_primary_failure()
            self.logger.warning(
                f"Primary LLM failed: {primary_err}. Attempting immediate secondary fallback...",
                metadata={
                    "primary_error": str(primary_err),
                    "consecutive_failures": self._primary_failure_count,
                },
            )
            return self._invoke_secondary(messages, config, primary_err=primary_err, **kwargs)

    def _invoke_secondary(
        self,
        messages: list[BaseMessage],
        config: RunnableConfig | None = None,
        primary_err: Exception | None = None,
        **kwargs: Any,
    ) -> BaseMessage:
        """Helper to invoke secondary client and handle ultimate failure."""
        if not self.secondary_client:
            err_msg = (
                f"Primary LLM failed and no secondary fallback available: {primary_err}"
                if primary_err
                else "Primary LLM circuit is OPEN and no secondary client available"
            )
            raise RuntimeError(err_msg) from primary_err

        try:
            start_t = time.perf_counter()
            response = self.secondary_client.invoke(messages, config=config, **kwargs)
            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            self.logger.info(
                f"Secondary fallback LLM succeeded in {elapsed_ms:.1f}ms",
                metadata={"duration_ms": elapsed_ms},
            )
            return response
        except Exception as secondary_err:
            self.logger.error(
                f"Secondary fallback LLM also failed: {secondary_err}",
                metadata={"secondary_error": str(secondary_err)},
            )
            raise RuntimeError(
                f"All LLM providers failed. Primary: '{primary_err}' | Secondary: '{secondary_err}'"
            ) from secondary_err

    # --- Asynchronous Invocation ---

    async def ainvoke(
        self,
        messages: list[BaseMessage],
        config: RunnableConfig | None = None,
        **kwargs: Any,
    ) -> BaseMessage:
        """Asynchronously generate response with strict timeout enforcement and fast failover."""
        config = self._normalize_config(config)
        circuit_open = self.is_primary_circuit_open(
            self.circuit_breaker_failures, self.circuit_breaker_cooldown
        )

        if circuit_open and self.secondary_client:
            self.logger.warning(
                "Primary provider circuit is OPEN. Routing async call directly to secondary provider.",
                metadata={"consecutive_failures": self._primary_failure_count},
            )
            return await self._ainvoke_secondary(messages, config, **kwargs)

        try:
            start_t = time.perf_counter()
            response = await asyncio.wait_for(
                self.primary_client.ainvoke(messages, config=config, **kwargs),
                timeout=self.primary_timeout,
            )
            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            self.record_primary_success()
            self.logger.debug(
                f"Primary async LLM completed in {elapsed_ms:.1f}ms",
                metadata={"duration_ms": elapsed_ms},
            )
            return response

        except TimeoutError:
            self.record_primary_failure()
            primary_err = TimeoutError(f"Primary LLM timed out after {self.primary_timeout}s")
            self.logger.warning(
                f"Primary LLM timed out ({self.primary_timeout}s). Falling back immediately to secondary provider...",
                metadata={"consecutive_failures": self._primary_failure_count},
            )
            return await self._ainvoke_secondary(
                messages, config, primary_err=primary_err, **kwargs
            )

        except Exception as primary_err:
            self.record_primary_failure()
            self.logger.warning(
                f"Primary async LLM failed: {primary_err}. Attempting secondary fallback...",
                metadata={
                    "primary_error": str(primary_err),
                    "consecutive_failures": self._primary_failure_count,
                },
            )
            return await self._ainvoke_secondary(
                messages, config, primary_err=primary_err, **kwargs
            )

    async def _ainvoke_secondary(
        self,
        messages: list[BaseMessage],
        config: RunnableConfig | None = None,
        primary_err: Exception | None = None,
        **kwargs: Any,
    ) -> BaseMessage:
        """Helper to invoke secondary client asynchronously with strict timeout."""
        if not self.secondary_client:
            err_msg = (
                f"Primary async LLM failed and no secondary fallback available: {primary_err}"
                if primary_err
                else "Primary LLM circuit is OPEN and no secondary client available"
            )
            raise RuntimeError(err_msg) from primary_err

        try:
            start_t = time.perf_counter()
            response = await asyncio.wait_for(
                self.secondary_client.ainvoke(messages, config=config, **kwargs),
                timeout=self.secondary_timeout,
            )
            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            self.logger.info(
                f"Secondary async fallback LLM succeeded in {elapsed_ms:.1f}ms",
                metadata={"duration_ms": elapsed_ms},
            )
            return response
        except TimeoutError:
            secondary_timeout_err = TimeoutError(
                f"Secondary fallback LLM also timed out after {self.secondary_timeout}s"
            )
            self.logger.error(
                "Secondary async fallback LLM timed out",
                metadata={"timeout_s": self.secondary_timeout},
            )
            raise RuntimeError(
                f"All LLM providers failed. Primary: '{primary_err}' | Secondary timed out after {self.secondary_timeout}s"
            ) from secondary_timeout_err
        except Exception as secondary_err:
            self.logger.error(
                f"Secondary async fallback LLM failed: {secondary_err}",
                metadata={"secondary_error": str(secondary_err)},
            )
            raise RuntimeError(
                f"All LLM providers failed. Primary: '{primary_err}' | Secondary: '{secondary_err}'"
            ) from secondary_err

    # --- Synchronous Streaming ---

    def stream(
        self,
        messages: list[BaseMessage],
        config: RunnableConfig | None = None,
        **kwargs: Any,
    ) -> Iterator[BaseMessageChunk]:
        """Stream chunks synchronously with initial connection failover."""
        config = self._normalize_config(config)
        circuit_open = self.is_primary_circuit_open(
            self.circuit_breaker_failures, self.circuit_breaker_cooldown
        )

        if circuit_open and self.secondary_client:
            self.logger.warning(
                "Primary provider circuit is OPEN. Streaming directly from secondary provider."
            )
            yield from self.secondary_client.stream(messages, config=config, **kwargs)
            return

        yielded_any = False
        try:
            for chunk in self.primary_client.stream(messages, config=config, **kwargs):
                yielded_any = True
                yield chunk
            self.record_primary_success()

        except Exception as primary_err:
            if not yielded_any and self.secondary_client:
                self.record_primary_failure()
                self.logger.warning(
                    f"Primary stream failed before yielding: {primary_err}. Failing over to secondary stream...",
                    metadata={"primary_error": str(primary_err)},
                )
                yield from self.secondary_client.stream(messages, config=config, **kwargs)
            else:
                self.logger.error(f"Primary stream error mid-generation: {primary_err}")
                raise

    # --- Asynchronous Streaming ---

    async def astream(
        self,
        messages: list[BaseMessage],
        config: RunnableConfig | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[BaseMessageChunk]:
        """Stream chunks asynchronously with initial connection failover."""
        config = self._normalize_config(config)
        circuit_open = self.is_primary_circuit_open(
            self.circuit_breaker_failures, self.circuit_breaker_cooldown
        )

        if circuit_open and self.secondary_client:
            self.logger.warning(
                "Primary provider circuit is OPEN. Streaming async directly from secondary provider."
            )
            async for chunk in self.secondary_client.astream(messages, config=config, **kwargs):
                yield chunk
            return

        yielded_any = False
        try:
            async for chunk in self.primary_client.astream(messages, config=config, **kwargs):
                yielded_any = True
                yield chunk
            self.record_primary_success()

        except Exception as primary_err:
            if not yielded_any and self.secondary_client:
                self.record_primary_failure()
                self.logger.warning(
                    f"Primary async stream failed before yielding: {primary_err}. Failing over to secondary stream...",
                    metadata={"primary_error": str(primary_err)},
                )
                async for chunk in self.secondary_client.astream(messages, config=config, **kwargs):
                    yield chunk
            else:
                self.logger.error(f"Primary async stream error mid-generation: {primary_err}")
                raise
