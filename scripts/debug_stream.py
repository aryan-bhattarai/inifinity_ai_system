"""Manual smoke script that logs in and prints the raw ``/api/chat/stream`` SSE lines.

Posts a login request to a locally running API (``http://localhost:8096``) with a hard-coded
demo user and password, then POSTs the message ``hello`` to ``/api/chat/stream`` with the returned
bearer token and prints every line of the server-sent-event response as it arrives. Any error
(including the HTTP error body) is printed instead of raised. It is a debugging aid for the
streaming endpoint, not a test: it asserts nothing.

This script talks to a LIVE running API (and therefore to its database, Redis, the LLM Guard
server and the LLM provider). ``run()`` is called at import time.

Depends on:
    - ``json``, ``urllib.request``: standard-library HTTP client; no project modules are imported.

Used by:
    - No importers; run manually (``python scripts/debug_stream.py``) against a running API.
      Not collected by pytest (``pyproject.toml`` only collects ``tests/``).

Notes:
    - The login payload uses the legacy ``user_id`` shape; the current login endpoint expects
      ``client_id``, ``username`` and ``password``, so this script may now get HTTP 422.
    - The credentials in the file are demo values and must never be reused for real accounts.
"""

import json
import urllib.request


def run():
    """Log in, open the chat stream with ``hello`` and print each SSE line; print errors."""
    try:
        # 1. Login
        req = urllib.request.Request(
            "http://localhost:8096/api/auth/login",
            data=json.dumps({"user_id": "0104", "password": "abc"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = urllib.request.urlopen(req)
        token = json.loads(resp.read().decode("utf-8"))["access_token"]
        print("Got token")

        # 2. Stream
        req2 = urllib.request.Request(
            "http://localhost:8096/api/chat/stream",
            data=json.dumps({"message": "hello"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        )
        response = urllib.request.urlopen(req2)
        print("Response received, reading chunks...")
        while True:
            chunk = response.readline()
            if not chunk:
                break
            print(chunk.decode("utf-8").strip())

    except Exception as e:
        print(f"Error: {e}")
        if hasattr(e, "read"):
            print(e.read().decode("utf-8"))


run()
