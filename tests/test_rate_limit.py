"""Tests for the per-user rate limiter (``app.api.rate_limit``).

Covers: parsing ``"<count>/<second|minute|hour>"``; the first ``limit`` requests pass and the next
is refused with a wait time; identities are independent (the same user id at two clients does not
share a counter); the window expiry is set together with the counter; Redis being down lets requests
through (fail open, logged); and the FastAPI dependency answers HTTP 429 with ``Retry-After`` or
returns the user.

Production module under test: ``app.api.rate_limit``.

Depends on:
    - ``redis``: ``RedisError`` for the outage case.
    - ``app.services.user_service``: ``UserContext``.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - ``FakeRedis`` implements only the transaction pipeline the limiter uses (SET NX EX, INCR, TTL).
"""

import unittest
from unittest.mock import MagicMock

import redis
from fastapi import HTTPException

from app.api.rate_limit import (
    RateRule,
    RedisRateLimiter,
    enforce_rate_limit,
    parse_rate_limit,
)
from app.services.user_service import UserContext


class FakePipeline:
    """Queues commands and runs them in order on ``execute``."""

    def __init__(self, store: "FakeRedis") -> None:
        self._store = store
        self._queue: list[tuple] = []

    def set(self, key, value, ex=None, nx=False):
        self._queue.append(("set", key, value, ex, nx))
        return self

    def incr(self, key):
        self._queue.append(("incr", key))
        return self

    def ttl(self, key):
        self._queue.append(("ttl", key))
        return self

    def execute(self):
        if self._store.down:
            raise redis.RedisError("down")
        results = []
        for command, key, *rest in self._queue:
            if command == "set":
                value, ex, nx = rest
                if not (nx and key in self._store.values):
                    self._store.values[key] = value
                    self._store.expiry[key] = ex
                results.append(True)
            elif command == "incr":
                self._store.values[key] += 1
                results.append(self._store.values[key])
            else:
                results.append(self._store.expiry.get(key, -1))
        return results


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, int] = {}
        self.expiry: dict[str, int] = {}
        self.down = False

    def pipeline(self, transaction=True):
        return FakePipeline(self)


def limiter(limit: int = 3, window: int = 60, client: FakeRedis | None = None) -> RedisRateLimiter:
    return RedisRateLimiter(client or FakeRedis(), RateRule(limit, window), logger=MagicMock())


class ParseTests(unittest.TestCase):
    def test_valid_rules(self) -> None:
        self.assertEqual(parse_rate_limit("20/minute"), RateRule(20, 60))
        self.assertEqual(parse_rate_limit(" 5 / second "), RateRule(5, 1))
        self.assertEqual(parse_rate_limit("100/hour"), RateRule(100, 3600))

    def test_invalid_rules_are_rejected(self) -> None:
        for bad in ("", "20", "20/day", "x/minute", "0/minute", "-1/minute", "20 per minute"):
            with self.assertRaises(ValueError, msg=bad):
                parse_rate_limit(bad)


class LimiterTests(unittest.TestCase):
    def test_allows_up_to_the_limit_then_refuses_with_a_wait_time(self) -> None:
        rl = limiter(limit=3, window=60)
        self.assertTrue(all(rl.check("bank-a:u1").allowed for _ in range(3)))
        refused = rl.check("bank-a:u1")
        self.assertFalse(refused.allowed)
        self.assertEqual(refused.retry_after_seconds, 60)

    def test_identities_are_independent(self) -> None:
        rl = limiter(limit=1)
        self.assertTrue(rl.check("bank-a:0093").allowed)
        self.assertFalse(rl.check("bank-a:0093").allowed)
        self.assertTrue(rl.check("bank-b:0093").allowed)  # same user id, other client
        self.assertTrue(rl.check("bank-a:0094").allowed)

    def test_the_counter_always_gets_an_expiry(self) -> None:
        client = FakeRedis()
        limiter(window=45, client=client).check("bank-a:u1")
        self.assertEqual(client.expiry["rate:bank-a:u1"], 45)

    def test_redis_outage_lets_requests_through(self) -> None:
        client = FakeRedis()
        client.down = True
        self.assertTrue(limiter(client=client).check("bank-a:u1").allowed)


class DependencyTests(unittest.TestCase):
    USER = UserContext("u1", "User", ("001",), client_id="bank-a")

    def test_returns_the_user_when_allowed(self) -> None:
        self.assertIs(enforce_rate_limit(self.USER, limiter(limit=1)), self.USER)

    def test_raises_429_with_retry_after_when_over_the_limit(self) -> None:
        rl = limiter(limit=1, window=30)
        enforce_rate_limit(self.USER, rl)
        with self.assertRaises(HTTPException) as raised:
            enforce_rate_limit(self.USER, rl)
        self.assertEqual(raised.exception.status_code, 429)
        self.assertEqual(raised.exception.headers["Retry-After"], "30")

    def test_a_disabled_limiter_never_blocks(self) -> None:
        for _ in range(100):
            self.assertIs(enforce_rate_limit(self.USER, None), self.USER)

    def test_the_counter_is_keyed_by_client_and_user(self) -> None:
        client = FakeRedis()
        enforce_rate_limit(self.USER, limiter(client=client))
        self.assertIn("rate:bank-a:u1", client.values)


if __name__ == "__main__":
    unittest.main()
