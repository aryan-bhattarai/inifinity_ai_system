"""Tests for the Redis login throttle and the LLM Guard failure policy of the security pipeline.

Covers ``RedisLoginThrottle`` (locks at the limit and reports the wait time, keys are independent,
reset clears the count, and a Redis outage degrades to allowing attempts, i.e. fail-open) and
``SecurityPipeline.process`` when the Guard is unreachable: ``fail_open=True`` lets the request
through unchanged, ``fail_open=False`` raises ``SecurityViolationException``.

Production modules under test: ``app.auth.throttle`` and ``app.security.pipeline``.

Depends on:
    - ``app.auth.throttle``: ``RedisLoginThrottle``.
    - ``app.security.models``, ``app.security.pipeline``: exception and pipeline.
    - ``redis``: ``RedisError`` for simulated outages.
    - ``unittest.mock``: replaces the Guard client.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - The throttle fail-open choice is deliberate and covered here; do not change it silently.
"""

import unittest
from unittest.mock import MagicMock, patch

import redis

from app.auth.throttle import RedisLoginThrottle
from app.security.models import SecurityViolationException
from app.security.pipeline import SecurityPipeline


class FakeRedis:
    """Counter-style Redis double: ``incr``, ``get``, ``expire``, ``ttl`` and ``delete``."""

    def __init__(self) -> None:
        self.values: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    def get(self, key):
        return self.values.get(key)

    def incr(self, key):
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    def expire(self, key, seconds):
        self.ttls[key] = seconds

    def ttl(self, key):
        return self.ttls.get(key, -1)

    def delete(self, key):
        self.values.pop(key, None)


class RedisLoginThrottleTests(unittest.TestCase):
    """Lockout, isolation, reset and outage behaviour of ``RedisLoginThrottle``."""

    def setUp(self) -> None:
        self.client = FakeRedis()
        self.throttle = RedisLoginThrottle(
            self.client, max_failures=3, lockout_seconds=600, logger=MagicMock()
        )

    def test_locks_at_the_limit_and_reports_wait_time(self) -> None:
        for _ in range(2):
            self.throttle.record_failure("bank-a:ram")
        self.assertEqual(self.throttle.retry_after("bank-a:ram"), 0)
        self.throttle.record_failure("bank-a:ram")
        self.assertEqual(self.throttle.retry_after("bank-a:ram"), 600)

    def test_keys_are_independent(self) -> None:
        for _ in range(3):
            self.throttle.record_failure("bank-a:ram")
        self.assertEqual(self.throttle.retry_after("bank-b:ram"), 0)

    def test_reset_clears_the_count(self) -> None:
        for _ in range(3):
            self.throttle.record_failure("bank-a:ram")
        self.throttle.reset("bank-a:ram")
        self.assertEqual(self.throttle.retry_after("bank-a:ram"), 0)

    def test_redis_outage_degrades_to_allowing_attempts(self) -> None:
        broken = MagicMock()
        for method in ("get", "incr", "expire", "ttl", "delete"):
            getattr(broken, method).side_effect = redis.RedisError("down")
        throttle = RedisLoginThrottle(broken, 3, 600, logger=MagicMock())
        self.assertEqual(throttle.retry_after("k"), 0)
        throttle.record_failure("k")
        throttle.reset("k")


class GuardFailurePolicyTests(unittest.TestCase):
    """Fail-open versus fail-closed handling when the Guard scan raises."""

    def pipeline(self, fail_open: bool) -> SecurityPipeline:
        """Build a pipeline whose mocked Guard client always raises ``ConnectionError``."""
        with patch("app.security.pipeline.AnalyticsGuardClient") as guard:
            guard.return_value.scan_input.side_effect = ConnectionError("guard down")
            return SecurityPipeline(logger=MagicMock(), fail_open=fail_open)

    def test_fail_open_lets_the_request_through(self) -> None:
        self.assertEqual(self.pipeline(True).process("hello").sanitized_input, "hello")

    def test_fail_closed_rejects_when_the_guard_is_down(self) -> None:
        with self.assertRaises(SecurityViolationException):
            self.pipeline(False).process("hello")


if __name__ == "__main__":
    unittest.main()
