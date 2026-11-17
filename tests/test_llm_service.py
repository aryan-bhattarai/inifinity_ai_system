"""Tests for ``LLMService``: primary/fallback routing, failover timing and the circuit breaker.

Covers sync and async ``invoke``/``ainvoke``, ``stream``/``astream`` on the primary and on fallback
after a primary error, a strict timeout that triggers fast failover, the circuit breaker skipping
the primary after consecutive failures and resetting on recovery, ``RuntimeError`` when all
providers fail, and ``_normalize_config`` injecting the presenter callback into plain, callback
manager and existing-list configs.

Production module under test: ``app.llm.service``.

Depends on:
    - ``app.llm.service``: ``LLMService``.
    - ``langchain_core.messages``: ``AIMessage`` and chunk types returned by the fake client.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - No real provider is called; ``FakeSyncAsyncClient`` replaces every model client.
    - The circuit breaker is class-level state, so ``setUp`` and ``tearDown`` reset it.
"""

import asyncio
import time
import unittest
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

from app.config import get_settings
from app.llm.service import LLMService


class FakeSyncAsyncClient:
    """Mock client implementing both sync and async LangChain interfaces."""

    def __init__(
        self,
        name: str = "fake",
        should_fail: bool = False,
        fail_error: Exception | None = None,
        delay_s: float = 0.0,
    ):
        self.name = name
        self.should_fail = should_fail
        self.fail_error = fail_error or RuntimeError(f"{name} network error")
        self.delay_s = delay_s

    def invoke(self, messages, config=None, **kwargs):
        if self.delay_s > 0:
            time.sleep(self.delay_s)
        if self.should_fail:
            raise self.fail_error
        return AIMessage(content=f"{self.name}_sync_response")

    async def ainvoke(self, messages, config=None, **kwargs):
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        if self.should_fail:
            raise self.fail_error
        return AIMessage(content=f"{self.name}_async_response")

    def stream(self, messages, config=None, **kwargs):
        if self.should_fail:
            raise self.fail_error
        yield AIMessageChunk(content=f"{self.name}_chunk_1")
        yield AIMessageChunk(content=f"{self.name}_chunk_2")

    async def astream(self, messages, config=None, **kwargs):
        if self.should_fail:
            raise self.fail_error
        yield AIMessageChunk(content=f"{self.name}_achunk_1")
        yield AIMessageChunk(content=f"{self.name}_achunk_2")

    def bind_tools(self, tools, **kwargs):
        return self


class TestLLMService(unittest.TestCase):
    """Routing, failover and circuit-breaker behaviour of ``LLMService``."""

    def setUp(self):
        LLMService.reset_circuit_breaker()

    def tearDown(self):
        LLMService.reset_circuit_breaker()

    def test_invoke_primary_success(self):
        primary = FakeSyncAsyncClient("primary")
        secondary = FakeSyncAsyncClient("secondary")
        service = LLMService(
            primary_client=primary,
            secondary_client=secondary,
        )

        response = service.invoke([HumanMessage(content="Hello")])
        self.assertEqual(response.content, "primary_sync_response")
        self.assertEqual(service._primary_failure_count, 0)
        self.assertFalse(service.is_primary_circuit_open())

    def test_invoke_fallback_on_primary_failure(self):
        primary = FakeSyncAsyncClient("primary", should_fail=True)
        secondary = FakeSyncAsyncClient("secondary")
        service = LLMService(
            primary_client=primary,
            secondary_client=secondary,
        )

        response = service.invoke([HumanMessage(content="Hello")])
        self.assertEqual(response.content, "secondary_sync_response")
        self.assertEqual(service._primary_failure_count, 1)

    def test_ainvoke_primary_success(self):
        async def _test():
            primary = FakeSyncAsyncClient("primary")
            secondary = FakeSyncAsyncClient("secondary")
            service = LLMService(
                primary_client=primary,
                secondary_client=secondary,
                primary_timeout=5.0,
            )

            response = await service.ainvoke([HumanMessage(content="Hello")])
            self.assertEqual(response.content, "primary_async_response")
            self.assertEqual(service._primary_failure_count, 0)

        asyncio.run(_test())

    def test_ainvoke_fallback_on_primary_failure(self):
        async def _test():
            primary = FakeSyncAsyncClient("primary", should_fail=True)
            secondary = FakeSyncAsyncClient("secondary")
            service = LLMService(
                primary_client=primary,
                secondary_client=secondary,
            )

            response = await service.ainvoke([HumanMessage(content="Hello")])
            self.assertEqual(response.content, "secondary_async_response")
            self.assertEqual(service._primary_failure_count, 1)

        asyncio.run(_test())

    def test_ainvoke_strict_timeout_triggers_fast_failover(self):
        async def _test():
            # Primary hangs for 2.0s, but primary_timeout is 0.1s
            primary = FakeSyncAsyncClient("primary_hanging", delay_s=2.0)
            secondary = FakeSyncAsyncClient("secondary_fast")
            service = LLMService(
                primary_client=primary,
                secondary_client=secondary,
                primary_timeout=0.1,  # 100ms strict timeout
                secondary_timeout=2.0,
            )

            t0 = time.perf_counter()
            response = await service.ainvoke([HumanMessage(content="Hello")])
            elapsed = time.perf_counter() - t0

            # Must failover to secondary and complete quickly (< 0.5s instead of waiting 2.0s)
            self.assertEqual(response.content, "secondary_fast_async_response")
            self.assertLess(elapsed, 0.8)
            self.assertEqual(service._primary_failure_count, 1)

        asyncio.run(_test())

    def test_circuit_breaker_skips_primary_after_consecutive_failures(self):
        primary = FakeSyncAsyncClient("primary_broken", should_fail=True)
        secondary = FakeSyncAsyncClient("secondary")
        service = LLMService(
            primary_client=primary,
            secondary_client=secondary,
        )
        service.circuit_breaker_failures = 3
        service.circuit_breaker_cooldown = 60.0

        # Trigger 3 failures
        for _ in range(3):
            service.invoke([HumanMessage(content="test")])

        self.assertEqual(service._primary_failure_count, 3)
        self.assertTrue(service.is_primary_circuit_open(threshold=3, cooldown=60.0))

        # Now spy on primary: next invoke must NOT even call primary.invoke!
        primary.invoke = MagicMock(side_effect=RuntimeError("Should not be called!"))
        res = service.invoke([HumanMessage(content="test")])
        self.assertEqual(res.content, "secondary_sync_response")
        primary.invoke.assert_not_called()

    def test_circuit_breaker_resets_on_primary_recovery(self):
        primary = FakeSyncAsyncClient("primary")
        service = LLMService(
            primary_client=primary,
            secondary_client=None,
        )
        # Simulate previous failures
        service.record_primary_failure()
        service.record_primary_failure()
        self.assertEqual(service._primary_failure_count, 2)

        # Successful call resets failure count
        res = service.invoke([HumanMessage(content="test")])
        self.assertEqual(res.content, "primary_sync_response")
        self.assertEqual(service._primary_failure_count, 0)
        self.assertFalse(service.is_primary_circuit_open())

    def test_stream_primary_success(self):
        primary = FakeSyncAsyncClient("primary")
        secondary = FakeSyncAsyncClient("secondary")
        service = LLMService(
            primary_client=primary,
            secondary_client=secondary,
        )

        chunks = list(service.stream([HumanMessage(content="test")]))
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].content, "primary_chunk_1")
        self.assertEqual(chunks[1].content, "primary_chunk_2")

    def test_stream_fallback_on_primary_error(self):
        primary = FakeSyncAsyncClient("primary", should_fail=True)
        secondary = FakeSyncAsyncClient("secondary")
        service = LLMService(
            primary_client=primary,
            secondary_client=secondary,
        )

        chunks = list(service.stream([HumanMessage(content="test")]))
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].content, "secondary_chunk_1")
        self.assertEqual(chunks[1].content, "secondary_chunk_2")

    def test_astream_primary_and_fallback(self):
        async def _test():
            primary = FakeSyncAsyncClient("primary", should_fail=True)
            secondary = FakeSyncAsyncClient("secondary")
            service = LLMService(
                primary_client=primary,
                secondary_client=secondary,
            )

            chunks = []
            async for chunk in service.astream([HumanMessage(content="test")]):
                chunks.append(chunk)

            self.assertEqual(len(chunks), 2)
            self.assertEqual(chunks[0].content, "secondary_achunk_1")
            self.assertEqual(chunks[1].content, "secondary_achunk_2")

        asyncio.run(_test())

    def test_all_providers_failed_raises_runtime_error(self):
        primary = FakeSyncAsyncClient("primary", should_fail=True)
        secondary = FakeSyncAsyncClient("secondary", should_fail=True)
        service = LLMService(
            primary_client=primary,
            secondary_client=secondary,
        )

        with self.assertRaises(RuntimeError) as ctx:
            service.invoke([HumanMessage(content="test")])
        self.assertIn("All LLM providers failed", str(ctx.exception))

    def test_normalize_config_injects_presenter_callback(self):
        mock_handler = MagicMock()
        config = {
            "configurable": {
                "thread_id": "123",
                "presenter_callback": mock_handler,
            }
        }

        normalized = LLMService._normalize_config(config)
        self.assertIn("callbacks", normalized)
        self.assertIn(mock_handler, normalized["callbacks"])

    def test_normalize_config_with_callback_manager(self):
        from langchain_core.callbacks import BaseCallbackHandler, CallbackManager

        mock_handler = BaseCallbackHandler()
        manager = CallbackManager([])
        config = {
            "callbacks": manager,
            "configurable": {
                "thread_id": "123",
                "presenter_callback": mock_handler,
            },
        }

        normalized = LLMService._normalize_config(config)
        self.assertIs(normalized["callbacks"], manager)
        self.assertIn(mock_handler, manager.handlers)

    def test_normalize_config_with_existing_list(self):
        existing_handler = MagicMock()
        mock_handler = MagicMock()
        config = {
            "callbacks": [existing_handler],
            "configurable": {
                "thread_id": "123",
                "presenter_callback": mock_handler,
            },
        }

        normalized = LLMService._normalize_config(config)
        self.assertEqual(len(normalized["callbacks"]), 2)
        self.assertIn(existing_handler, normalized["callbacks"])
        self.assertIn(mock_handler, normalized["callbacks"])


class SecondaryConfigurationTests(unittest.TestCase):
    """The fallback model is built from settings only when one is configured."""

    def service(self, **settings_update) -> tuple[LLMService, MagicMock, MagicMock]:
        settings = get_settings().model_copy(update=settings_update)
        logger = MagicMock()
        with (
            patch("app.llm.service.get_settings", return_value=settings),
            patch("app.llm.service.LLMFactory.create_client") as create,
        ):
            service = LLMService(primary_client=FakeSyncAsyncClient("primary"), logger=logger)
        return service, create, logger

    def test_no_configured_fallback_is_warned_about_and_never_built(self) -> None:
        service, create, logger = self.service(SECONDARY_LLM_PROVIDER="", SECONDARY_LLM_MODEL="")

        self.assertIsNone(service.secondary_client)
        create.assert_not_called()
        logger.warning.assert_called_once()

    def test_a_configured_fallback_is_built_with_its_own_model(self) -> None:
        service, create, _ = self.service(
            SECONDARY_LLM_PROVIDER="openrouter", SECONDARY_LLM_MODEL="other/model"
        )

        self.assertIs(create.return_value, service.secondary_client)
        self.assertEqual("other/model", create.call_args.kwargs["model_name"])


if __name__ == "__main__":
    unittest.main()
