"""HTTP client for the INFINITY API, used by the Streamlit demo page.

Layer: demo tooling (not part of the application). ``DemoApiClient`` logs in with client id,
username and password, keeps the access and refresh tokens, sends the bearer token on every call
and renews the pair once, transparently, when the API answers 401. ``stream_chat`` reads the
Server-Sent Events of ``POST /api/chat/stream`` and yields ``StreamEvent`` items. It knows nothing
about Streamlit, so it is tested with a mock transport.

Depends on:
    - ``httpx``: HTTP client.

Used by:
    - ``streamlit_app``: the demo page.
    - ``tests.test_demo_api_client``.

Notes:
    - Tokens live only in this object (memory); nothing is written to disk or logged.
    - A failed renewal clears the tokens and raises ``SessionExpiredError``: sign in again.
    - Only one renewal runs at a time (the page is single-threaded), which the API requires:
      a refresh token used twice ends the whole session.
"""

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://localhost:8090"
REQUEST_TIMEOUT_SECONDS = 60.0
STREAM_TIMEOUT_SECONDS = 300.0
HEALTH_TIMEOUT_SECONDS = 15.0
UNAUTHORIZED = 401
VALIDATION_MESSAGE_PREFIX = "Value error, "  # how pydantic prefixes a validator's message


class ApiError(Exception):
    """The API answered with an error status; ``status`` and ``detail`` explain it."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


class SessionExpiredError(ApiError):
    """The session cannot be renewed; the user must sign in again."""


@dataclass(frozen=True)
class StreamEvent:
    """One Server-Sent Event: its name (token, chart, tool_start, error, done) and JSON data."""

    name: str
    data: dict[str, Any]


def parse_sse(lines: Iterable[str]) -> Iterator[StreamEvent]:
    """Turns SSE text lines into events; a blank line ends an event."""
    name = "message"
    data_lines: list[str] = []
    for line in lines:
        if line == "":
            if data_lines:
                yield StreamEvent(name, _decode(data_lines))
            name, data_lines = "message", []
        elif line.startswith("event:"):
            name = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:") :].strip())
    if data_lines:
        yield StreamEvent(name, _decode(data_lines))


def _decode(data_lines: list[str]) -> dict[str, Any]:
    """Parses the joined data lines as JSON; anything else is kept as ``{"text": ...}``."""
    raw = "\n".join(data_lines)
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {"text": raw}
    return value if isinstance(value, dict) else {"value": value}


def _detail_of(response: httpx.Response) -> str:
    """The API's ``detail`` message, or the status text when there is none.

    A validation error (HTTP 422) carries a list of problems; their messages are joined.
    """
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, list):
        detail = " ".join(
            str(item.get("msg", "")).removeprefix(VALIDATION_MESSAGE_PREFIX)
            for item in detail
            if isinstance(item, dict)
        ).strip()
    return str(detail) if detail else response.reason_phrase


class DemoApiClient:
    """Calls the INFINITY API as one signed-in user."""

    def __init__(
        self, base_url: str = DEFAULT_BASE_URL, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"), transport=transport, timeout=REQUEST_TIMEOUT_SECONDS
        )
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self.profile: dict[str, Any] = {}

    @property
    def is_logged_in(self) -> bool:
        """True while an access token is held."""
        return self._access_token is not None

    def login(self, client_id: str, username: str, password: str) -> dict[str, Any]:
        """Signs in and keeps the tokens; returns who the user is (name, scope, branches)."""
        response = self._http.post(
            "/api/auth/login",
            json={"client_id": client_id, "username": username, "password": password},
        )
        if response.status_code != 200:
            raise ApiError(response.status_code, _detail_of(response))
        self._store_tokens(response.json())
        return self.profile

    def logout(self) -> None:
        """Ends the session on the server (best effort) and forgets the tokens."""
        if self._refresh_token:
            try:
                self._http.post("/api/auth/logout", json={"refresh_token": self._refresh_token})
            except httpx.HTTPError:
                pass
        self._clear()

    def readiness(self) -> dict[str, Any]:
        """The ``/readyz`` report; ``{}`` when the API cannot be reached."""
        try:
            return self._http.get("/readyz", timeout=HEALTH_TIMEOUT_SECONDS).json()
        except (httpx.HTTPError, ValueError):
            return {}

    def quick_questions(self) -> list[dict[str, str]]:
        """The ready-made questions."""
        return self._call("GET", "/api/chat/quick-questions")

    def quick_answer(self, question_id: str) -> str:
        """Runs a ready-made question and returns its answer text."""
        return self._call("POST", "/api/chat/quick", json={"question_id": question_id})["response"]

    def conversations(self, limit: int = 15) -> list[dict[str, Any]]:
        """The user's previous chats, newest first."""
        return self._call("GET", "/api/conversations", params={"limit": limit})["items"]

    def conversation_turns(self, conversation_id: str) -> list[dict[str, Any]]:
        """Every question and answer of one previous chat, oldest first."""
        return self._call("GET", f"/api/conversations/{conversation_id}")["turns"]

    def stream_chat(self, message: str, conversation_id: str | None) -> Iterator[StreamEvent]:
        """Sends a chat message and yields the answer events as they arrive."""
        body: dict[str, Any] = {"message": message}
        if conversation_id:
            body["conversation_id"] = conversation_id
        for attempt in (1, 2):
            with self._http.stream(
                "POST",
                "/api/chat/stream",
                json=body,
                headers=self._auth_headers(),
                timeout=STREAM_TIMEOUT_SECONDS,
            ) as response:
                if response.status_code == UNAUTHORIZED and attempt == 1:
                    response.read()
                    self._renew()
                    continue
                if response.status_code != 200:
                    response.read()
                    raise ApiError(response.status_code, _detail_of(response))
                yield from parse_sse(response.iter_lines())
                return

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        """One authenticated JSON call; renews the tokens once on 401."""
        response = self._http.request(method, path, headers=self._auth_headers(), **kwargs)
        if response.status_code == UNAUTHORIZED:
            self._renew()
            response = self._http.request(method, path, headers=self._auth_headers(), **kwargs)
        if response.status_code != 200:
            raise ApiError(response.status_code, _detail_of(response))
        return response.json()

    def _auth_headers(self) -> dict[str, str]:
        """Bearer token and client header, or an error when nobody is signed in."""
        if not self._access_token:
            raise SessionExpiredError(UNAUTHORIZED, "Not signed in")
        return {
            "Authorization": f"Bearer {self._access_token}",
            "X-Client-Id": str(self.profile.get("client_id", "")),
        }

    def _renew(self) -> None:
        """Trades the refresh token for a new pair; clears everything if that fails."""
        if not self._refresh_token:
            self._clear()
            raise SessionExpiredError(UNAUTHORIZED, "Session expired")
        response = self._http.post("/api/auth/refresh", json={"refresh_token": self._refresh_token})
        if response.status_code != 200:
            self._clear()
            raise SessionExpiredError(response.status_code, "Session expired")
        self._store_tokens(response.json())

    def _store_tokens(self, body: dict[str, Any]) -> None:
        """Keeps the new token pair and the user's identity."""
        self._access_token = body["access_token"]
        self._refresh_token = body["refresh_token"]
        self.profile = {
            key: body[key]
            for key in ("client_id", "user_id", "full_name", "scope", "allowed_branches")
        }

    def _clear(self) -> None:
        """Forgets the tokens and the user."""
        self._access_token = None
        self._refresh_token = None
        self.profile = {}
