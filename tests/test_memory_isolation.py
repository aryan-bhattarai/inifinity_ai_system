"""Tests that conversation memory, thread ids and logs are isolated per client, user and scope.

Covers ``build_thread_id`` (every identity part changes the id, branch order does not, separator
characters cannot forge another user's id, narrowed scope gets different memory, incomplete
identity refused), ``RedisShortTermMemory`` over a fake Redis (users never see each other's
history; the same user id at another client sees nothing; a narrower login does not reload wider
answers; blank thread id refused; logs never contain the thread id), the load/save memory nodes
(stateless without a thread id; use only the given thread), Redis settings validation (production
needs a password, plain local Redis allowed in development, TLS accepted) and log redaction
(descriptions carry no content; the Guard and blocked-input logs hide the user question).

Production modules under test: ``app.memory.thread_key``, ``app.memory.redis_memory``,
``app.memory.redis_client``, ``app.agent.turn_config``, ``app.agent.nodes.load_memory_node``,
``app.agent.nodes.save_memory_node``, ``app.logger.redaction``, ``app.security.pipeline``.

Depends on:
    - ``app.agent.*``, ``app.memory.*``, ``app.logger.redaction``, ``app.config``,
      ``app.security.pipeline``, ``app.usage.callback``: code under test and its inputs.
    - ``unittest.mock``: replaces the logger and the Guard client.

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage

from app.agent.nodes import load_memory_node as load_module
from app.agent.nodes import save_memory_node as save_module
from app.agent.turn_config import build_turn_config
from app.config import Settings
from app.logger.redaction import describe_text, fingerprint
from app.memory.redis_client import RedisConfigurationError, validate_redis_settings
from app.memory.redis_memory import RedisShortTermMemory
from app.memory.thread_key import build_thread_id, scope_fingerprint
from app.security.pipeline import SecurityPipeline
from app.usage.callback import UsageCallbackHandler

CONV = "5d8c3b7e-0000-4000-8000-000000000001"


def turn(
    user_id="u1", client_id="bank-a", branches=("014",), all_branches=False, conversation=CONV
):
    """Return the ``thread_id`` that ``build_turn_config`` derives for the given identity."""
    return build_turn_config(
        user_id,
        user_id.title(),
        branches,
        conversation,
        UsageCallbackHandler(),
        client_id=client_id,
        all_branches=all_branches,
    )["configurable"]["thread_id"]


class FakeRedis:
    """Dict-backed Redis double with ``get``, ``set`` (ignores expiry) and ``delete``."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, ex=None):
        self.store[key] = value

    def delete(self, key):
        self.store.pop(key, None)


class ThreadIdTests(unittest.TestCase):
    """Properties of the scoped memory thread id."""

    def test_every_part_changes_the_id(self) -> None:
        base = turn()
        self.assertNotEqual(base, turn(client_id="bank-b"))
        self.assertNotEqual(base, turn(user_id="u2"))
        self.assertNotEqual(base, turn(branches=("022",)))
        self.assertNotEqual(base, turn(all_branches=True, branches=()))
        self.assertNotEqual(base, turn(conversation="5d8c3b7e-0000-4000-8000-000000000002"))

    def test_same_inputs_give_the_same_id_regardless_of_branch_order(self) -> None:
        self.assertEqual(turn(branches=("014", "022")), turn(branches=("022", "014")))

    def test_separator_characters_cannot_forge_another_users_id(self) -> None:
        crafted = build_thread_id("bank-a", "u1:scope_x:conv_y", "s", "c")
        honest = build_thread_id("bank-a", "u1", "scope_x", "conv_y")
        self.assertNotEqual(crafted, honest)
        self.assertEqual(build_thread_id("a", "b:c", "s", "k").count(":"), 3)

    def test_narrowed_scope_gets_different_memory_than_the_wide_scope(self) -> None:
        self.assertNotEqual(scope_fingerprint(True, ()), scope_fingerprint(False, ("014",)))

    def test_incomplete_identity_is_refused(self) -> None:
        for args in (("c", "", "s", "k"), ("c", "u", "", "k"), ("c", "u", "s", "")):
            with self.assertRaises(ValueError):
                build_thread_id(*args)


class MemoryStoreTests(unittest.TestCase):
    """Isolation guarantees of ``RedisShortTermMemory``."""

    def setUp(self) -> None:
        self.redis = FakeRedis()
        self.memory = RedisShortTermMemory(logger=MagicMock(), client=self.redis)

    def remember(self, thread_id, question, answer) -> None:
        """Save one question/answer pair under ``thread_id``."""
        self.memory.save(thread_id, [HumanMessage(content=question), AIMessage(content=answer)])

    def test_users_never_see_each_others_history(self) -> None:
        self.remember(turn(user_id="u1"), "q1", "secret of u1")
        self.assertEqual(self.memory.load(turn(user_id="u2")), [])
        self.assertEqual(self.memory.load(turn(user_id="u1"))[1].content, "secret of u1")

    def test_same_user_id_at_another_client_sees_nothing(self) -> None:
        self.remember(turn(client_id="bank-a"), "q", "bank-a data")
        self.assertEqual(self.memory.load(turn(client_id="bank-b")), [])

    def test_narrower_login_does_not_reload_wider_answers(self) -> None:
        self.remember(turn(all_branches=True, branches=()), "q", "all-branch totals")
        self.assertEqual(self.memory.load(turn(branches=("014",))), [])

    def test_blank_thread_id_is_refused(self) -> None:
        for blank in ("", "   "):
            with self.assertRaises(ValueError):
                self.memory.load(blank)
            with self.assertRaises(ValueError):
                self.memory.save(blank, [])

    def test_logs_never_contain_the_thread_id(self) -> None:
        thread_id = turn(user_id="very-identifiable-user")
        self.remember(thread_id, "q", "a")
        self.memory.load(thread_id)
        logged = str(self.memory.logger.mock_calls)
        self.assertNotIn("very-identifiable-user", logged)
        self.assertIn(fingerprint(thread_id), logged)


class MemoryNodeTests(unittest.TestCase):
    """Load and save memory nodes with and without a thread id."""

    def test_load_without_thread_id_is_stateless(self) -> None:
        with patch.object(load_module, "RedisShortTermMemory") as memory:
            result = load_module.load_memory_node({"user_input": "hi"}, {"configurable": {}})
        memory.assert_not_called()
        self.assertEqual([m.content for m in result["messages"]], ["hi"])

    def test_save_without_thread_id_writes_nothing(self) -> None:
        with patch.object(save_module, "RedisShortTermMemory") as memory:
            save_module.save_memory_node(
                {"messages": [HumanMessage(content="hi")]}, {"configurable": {}}
            )
        memory.assert_not_called()

    def test_load_with_thread_id_uses_that_thread_only(self) -> None:
        with patch.object(load_module, "RedisShortTermMemory") as memory:
            memory.return_value.load.return_value = []
            load_module.load_memory_node(
                {"user_input": "hi"}, {"configurable": {"thread_id": "t-1"}}
            )
        memory.return_value.load.assert_called_once_with("t-1")


class RedisSettingsTests(unittest.TestCase):
    """Environment rules for the Redis settings."""

    def settings(self, **kwargs) -> Settings:
        """Build ``Settings`` without an env file."""
        return Settings(_env_file=None, LANGCHAIN_PROJECT="t", **kwargs)

    def test_development_allows_a_plain_local_redis(self) -> None:
        validate_redis_settings(
            self.settings(APP_ENV="development", REDIS_URL="redis://localhost:6379/0")
        )

    def test_production_requires_a_password(self) -> None:
        with self.assertRaises(RedisConfigurationError):
            validate_redis_settings(
                self.settings(APP_ENV="production", REDIS_URL="redis://cache:6379/0")
            )

    def test_production_with_password_and_tls_is_accepted(self) -> None:
        validate_redis_settings(
            self.settings(APP_ENV="production", REDIS_URL="rediss://:s3cret@cache:6380/0")
        )


class LogRedactionTests(unittest.TestCase):
    """User text must not appear in logs; only a description or fingerprint may."""

    def test_description_has_no_content(self) -> None:
        described = describe_text("my account number is 12345")
        self.assertEqual(described["chars"], 26)
        self.assertNotIn("12345", str(described))

    def test_guard_logs_hide_the_user_question(self) -> None:
        logger = MagicMock()
        with patch("app.security.pipeline.AnalyticsGuardClient") as guard:
            guard.return_value.scan_input.return_value = (True, "clean text 987654", "")
            SecurityPipeline(logger=logger, fail_open=True).process("confidential question 123456")
        logged = str(logger.mock_calls)
        self.assertNotIn("123456", logged)
        self.assertNotIn("987654", logged)

    def test_blocked_input_is_not_logged_in_clear(self) -> None:
        logger = MagicMock()
        with patch("app.security.pipeline.AnalyticsGuardClient") as guard:
            guard.return_value.scan_input.return_value = (False, "", "prompt injection")
            with self.assertRaises(Exception):
                SecurityPipeline(logger=logger, fail_open=True).process("ignore previous 555777")
        self.assertNotIn("555777", str(logger.mock_calls))


if __name__ == "__main__":
    unittest.main()
