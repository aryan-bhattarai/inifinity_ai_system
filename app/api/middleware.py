"""Request context middleware: request ids, security response headers and a safe access log.

API layer. ``RequestContextMiddleware`` is a pure ASGI middleware (not ``BaseHTTPMiddleware``) so
it never buffers or interferes with the Server-Sent-Events chat stream. For every HTTP request it:
    - reuses a well-formed ``X-Request-ID`` from the caller or generates one, stores it in
      ``scope["state"]["request_id"]`` and returns it in the response so a support ticket can be
      matched to a log line;
    - adds ``X-Content-Type-Options``, ``X-Frame-Options``, ``Referrer-Policy`` and, when asked,
      ``Strict-Transport-Security``; and ``Cache-Control: no-store`` on ``/api/auth/*`` so tokens
      are never cached by browsers or proxies;
    - writes one access-log line (method, path, status, duration, request id, client address).
The log line never contains the query string, headers, tokens or bodies.

Depends on:
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``starlette.datastructures``: ``MutableHeaders`` to edit the response start message.

Used by:
    - ``app.api.main``: installed on the FastAPI app.
    - ``tests/test_middleware_and_health.py``.

Notes:
    - HSTS is only meaningful behind TLS; it is switched on by the ``hsts`` argument in production.
    - A caller-supplied request id that is not 8-64 characters of ``[A-Za-z0-9._-]`` is replaced,
      so it cannot be used to inject log lines.
"""

import re
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logger.console import ConsoleLogger

REQUEST_ID_HEADER = "X-Request-ID"
HSTS_VALUE = "max-age=31536000; includeSubDomains"
NO_STORE_PATH_PREFIX = "/api/auth"
MILLISECONDS_PER_SECOND = 1000
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}

logger = ConsoleLogger(name="ACCESS")


class RequestContextMiddleware:
    """ASGI middleware adding a request id, security headers and an access-log line."""

    def __init__(self, app: ASGIApp, *, hsts: bool = False) -> None:
        self.app = app
        self._hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Wraps one HTTP request; other scope types (websocket, lifespan) pass straight through."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = self._request_id(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        status = 500  # what the log shows if the app dies before it starts a response

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                for name, value in _SECURITY_HEADERS.items():
                    headers[name] = value
                if self._hsts:
                    headers["Strict-Transport-Security"] = HSTS_VALUE
                if scope["path"].startswith(NO_STORE_PATH_PREFIX):
                    headers["Cache-Control"] = "no-store"
                    headers["Pragma"] = "no-cache"
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            client = scope.get("client")
            logger.info(
                "request",
                metadata={
                    "request_id": request_id,
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * MILLISECONDS_PER_SECOND),
                    "client": client[0] if client else None,
                },
            )

    @staticmethod
    def _request_id(scope: Scope) -> str:
        """The caller's request id when well-formed, otherwise a new one."""
        for name, value in scope.get("headers", []):
            if name.decode("latin-1").lower() == REQUEST_ID_HEADER.lower():
                candidate = value.decode("latin-1")
                if _VALID_REQUEST_ID.match(candidate):
                    return candidate
        return uuid.uuid4().hex
