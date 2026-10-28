"""Tests for the request middleware and the health endpoints.

Covers ``RequestContextMiddleware``: a request id is generated or a well-formed caller one echoed,
a malformed one is replaced (no log injection), the security headers are present, ``no-store`` is
set only on ``/api/auth/*``, HSTS only when enabled, and the access log never contains the query
string or any token. Covers ``/healthz`` (always 200) and ``/readyz`` (200 when Redis, the control
database and the data database answer, 503 otherwise; the LLM Guard is reported separately and
decides ``chat_available``; no error text leaks).

Production modules under test: ``app.api.middleware`` and ``app.api.health``.

Depends on:
    - ``fastapi`` and its test client: a tiny app for the middleware, the real app for health.
    - ``app.api.main``: the real routes (probes are overridden, nothing is contacted).

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import middleware
from app.api.health import ReadinessProbes, get_readiness_probes
from app.api.middleware import RequestContextMiddleware


def tiny_app(hsts: bool = False) -> TestClient:
    """An app with the middleware and two routes."""
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware, hsts=hsts)

    @app.get("/api/auth/ping")
    def auth_ping() -> dict:
        return {"ok": True}

    @app.get("/api/other")
    def other() -> dict:
        return {"ok": True}

    return TestClient(app)


class MiddlewareTests(unittest.TestCase):
    def test_generates_a_request_id(self) -> None:
        response = tiny_app().get("/api/other")
        self.assertRegex(response.headers["X-Request-ID"], r"^[0-9a-f]{32}$")

    def test_echoes_a_well_formed_request_id(self) -> None:
        response = tiny_app().get("/api/other", headers={"X-Request-ID": "trace-12345678"})
        self.assertEqual(response.headers["X-Request-ID"], "trace-12345678")

    def test_replaces_a_malformed_request_id(self) -> None:
        for bad in ("short", "has space in it 123", "x" * 200, "new\\nline-forged-entry"):
            response = tiny_app().get("/api/other", headers={"X-Request-ID": bad})
            self.assertNotEqual(response.headers["X-Request-ID"], bad, bad)
            self.assertRegex(response.headers["X-Request-ID"], r"^[0-9a-f]{32}$")

    def test_adds_security_headers(self) -> None:
        headers = tiny_app().get("/api/other").headers
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")

    def test_tokens_are_never_cacheable(self) -> None:
        client = tiny_app()
        self.assertEqual(client.get("/api/auth/ping").headers["Cache-Control"], "no-store")
        self.assertNotIn("Cache-Control", client.get("/api/other").headers)

    def test_hsts_only_when_enabled(self) -> None:
        self.assertNotIn("Strict-Transport-Security", tiny_app().get("/api/other").headers)
        self.assertIn(
            "max-age", tiny_app(hsts=True).get("/api/other").headers["Strict-Transport-Security"]
        )

    def test_access_log_has_no_query_string_or_token(self) -> None:
        with patch.object(middleware, "logger") as log:
            tiny_app().get(
                "/api/other?token=SECRET-QUERY", headers={"Authorization": "Bearer SECRET-HEADER"}
            )
        logged = str(log.mock_calls)
        self.assertIn("/api/other", logged)
        self.assertNotIn("SECRET-QUERY", logged)
        self.assertNotIn("SECRET-HEADER", logged)
        self.assertIn("status", logged)


def probes(*, redis_ok=True, control_ok=True, data_ok=True, guard_up=True, guard_required=True):
    """A ``ReadinessProbes`` with controllable results."""

    def make(ok: bool):
        def probe() -> None:
            if not ok:
                raise RuntimeError(
                    "password=hunter2 host=10.1.2.3"
                )  # must never reach the response

        return probe

    return ReadinessProbes(
        required={
            "redis": make(redis_ok),
            "control_db": make(control_ok),
            "data_db": make(data_ok),
        },
        guard=lambda: guard_up,
        guard_required=guard_required,
    )


class HealthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from app.api import main

        cls.main = main
        cls.client = TestClient(main.app)

    def setUp(self) -> None:
        self.addCleanup(self.main.app.dependency_overrides.clear)

    def use(self, **kwargs) -> None:
        self.main.app.dependency_overrides[get_readiness_probes] = lambda: probes(**kwargs)

    def test_liveness_needs_nothing(self) -> None:
        response = self.client.get("/healthz")
        self.assertEqual((response.status_code, response.json()), (200, {"status": "ok"}))

    def test_ready_when_all_dependencies_answer(self) -> None:
        self.use()
        response = self.client.get("/readyz")
        body = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["status"], "ready")
        self.assertEqual(set(body["checks"]), {"redis", "control_db", "data_db"})
        self.assertTrue(body["chat_available"])

    def test_not_ready_when_any_required_dependency_is_down(self) -> None:
        for broken in ("redis_ok", "control_ok", "data_ok"):
            self.use(**{broken: False})
            response = self.client.get("/readyz")
            self.assertEqual(response.status_code, 503, broken)
            self.assertEqual(response.json()["status"], "not_ready")
            self.assertFalse(response.json()["chat_available"])

    def test_errors_never_leak_into_the_response(self) -> None:
        self.use(redis_ok=False)
        text = self.client.get("/readyz").text
        self.assertNotIn("hunter2", text)
        self.assertNotIn("10.1.2.3", text)
        self.assertIn("unavailable", text)

    def test_guard_down_means_no_chat_but_the_service_is_still_ready(self) -> None:
        self.use(guard_up=False, guard_required=True)
        response = self.client.get("/readyz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["llm_guard"], "down")
        self.assertFalse(response.json()["chat_available"])

    def test_guard_down_is_tolerated_when_fail_open_is_chosen(self) -> None:
        self.use(guard_up=False, guard_required=False)
        self.assertTrue(self.client.get("/readyz").json()["chat_available"])

    def test_real_responses_carry_a_request_id(self) -> None:
        self.assertIn("X-Request-ID", self.client.get("/healthz").headers)


class ProbeTimingTests(unittest.TestCase):
    def test_probes_run_in_parallel(self) -> None:
        """Three slow dependencies must cost one timeout, not three."""
        import time

        def slow() -> None:
            time.sleep(0.4)

        slow_probes = ReadinessProbes(
            required={"redis": slow, "control_db": slow, "data_db": slow},
            guard=lambda: True,
            guard_required=True,
        )
        started = time.perf_counter()
        results, ready = slow_probes.run()
        elapsed = time.perf_counter() - started
        self.assertTrue(ready)
        self.assertEqual(set(results.values()), {"ok"})
        self.assertLess(elapsed, 0.9, f"probes ran one after another ({elapsed:.2f}s)")


if __name__ == "__main__":
    unittest.main()
