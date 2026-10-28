"""Tests for the Streamlit demo's API client: login, bearer header, renewal on 401, SSE parsing.

Uses ``httpx.MockTransport``, so no API, network or browser is needed.
"""

import json
import unittest

import httpx

from scripts.demo_api_client import (
    ApiError,
    DemoApiClient,
    SessionExpiredError,
    parse_sse,
)

LOGIN_BODY = {
    "access_token": "access-1",
    "refresh_token": "refresh-1",
    "client_id": "demo",
    "user_id": "0001",
    "full_name": "Manish",
    "scope": "ALL",
    "allowed_branches": [],
}


def renewed_body() -> dict:
    """A token response after one renewal."""
    return {**LOGIN_BODY, "access_token": "access-2", "refresh_token": "refresh-2"}


class FakeApi:
    """Records requests and answers like the API; ``stale`` access tokens get a 401."""

    def __init__(self, refresh_ok: bool = True) -> None:
        self.requests: list[httpx.Request] = []
        self.refresh_ok = refresh_ok
        self.stale = {"access-1"}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/api/auth/login":
            body = json.loads(request.content)
            if body["password"] != "good":
                return httpx.Response(401, json={"detail": "Invalid credentials"})
            return httpx.Response(200, json=LOGIN_BODY)
        if path == "/api/auth/refresh":
            return (
                httpx.Response(200, json=renewed_body()) if self.refresh_ok else httpx.Response(401)
            )
        if path == "/api/auth/logout":
            return httpx.Response(204)
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token in self.stale:
            return httpx.Response(401, json={"detail": "Token expired"})
        if path == "/api/chat/stream":
            sse = 'event: token\r\ndata: {"text": "hello"}\r\n\r\nevent: done\r\ndata: {"conversation_id": "c1"}\r\n\r\n'
            return httpx.Response(
                200, content=sse.encode(), headers={"content-type": "text/event-stream"}
            )
        if path == "/api/conversations":
            return httpx.Response(200, json={"items": [{"conversation_id": "c1", "title": "t"}]})
        return httpx.Response(200, json=[{"id": "q1", "question": "Q?"}])


def make_client(api: FakeApi) -> DemoApiClient:
    """A client wired to the fake API."""
    return DemoApiClient("http://api.test", transport=httpx.MockTransport(api))


class LoginTests(unittest.TestCase):
    def test_login_keeps_identity_and_sends_bearer_and_client_header(self) -> None:
        api = FakeApi()
        api.stale = set()
        client = make_client(api)
        profile = client.login("demo", "0001", "good")
        client.quick_questions()
        self.assertEqual(profile["full_name"], "Manish")
        self.assertTrue(client.is_logged_in)
        sent = api.requests[-1]
        self.assertEqual(sent.headers["authorization"], "Bearer access-1")
        self.assertEqual(sent.headers["x-client-id"], "demo")

    def test_wrong_password_raises_and_stays_signed_out(self) -> None:
        client = make_client(FakeApi())
        with self.assertRaises(ApiError) as caught:
            client.login("demo", "0001", "bad")
        self.assertEqual(caught.exception.status, 401)
        self.assertFalse(client.is_logged_in)

    def test_calls_without_login_are_refused_locally(self) -> None:
        client = make_client(FakeApi())
        with self.assertRaises(SessionExpiredError):
            client.quick_questions()

    def test_logout_revokes_on_the_server_and_forgets_the_tokens(self) -> None:
        api = FakeApi()
        client = make_client(api)
        client.login("demo", "0001", "good")
        client.logout()
        self.assertFalse(client.is_logged_in)
        self.assertEqual(api.requests[-1].url.path, "/api/auth/logout")


class RenewalTests(unittest.TestCase):
    def test_an_expired_access_token_is_renewed_once_and_the_call_retried(self) -> None:
        api = FakeApi()
        client = make_client(api)
        client.login("demo", "0001", "good")
        self.assertEqual(client.quick_questions()[0]["id"], "q1")
        paths = [r.url.path for r in api.requests]
        self.assertEqual(paths.count("/api/auth/refresh"), 1)
        self.assertEqual(api.requests[-1].headers["authorization"], "Bearer access-2")

    def test_failed_renewal_signs_the_user_out(self) -> None:
        client = make_client(FakeApi(refresh_ok=False))
        client.login("demo", "0001", "good")
        with self.assertRaises(SessionExpiredError):
            client.quick_questions()
        self.assertFalse(client.is_logged_in)


class StreamTests(unittest.TestCase):
    def test_chat_stream_yields_events_and_renews_when_needed(self) -> None:
        api = FakeApi()
        client = make_client(api)
        client.login("demo", "0001", "good")
        events = list(client.stream_chat("hi", "c1"))
        self.assertEqual([e.name for e in events], ["token", "done"])
        self.assertEqual(events[0].data["text"], "hello")
        sent = json.loads(api.requests[-1].content)
        self.assertEqual(sent, {"message": "hi", "conversation_id": "c1"})

    def test_parse_sse_handles_multiline_and_unknown_data(self) -> None:
        lines = ["event: token", 'data: {"text": "a"}', "", "event: error", "data: plain words", ""]
        events = list(parse_sse(lines))
        self.assertEqual(events[0].data, {"text": "a"})
        self.assertEqual((events[1].name, events[1].data), ("error", {"text": "plain words"}))


if __name__ == "__main__":
    unittest.main()
