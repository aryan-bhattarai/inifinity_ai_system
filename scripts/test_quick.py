"""Manual probe of the quick-question endpoint: log in and print the answer for ``q1``.

Posts a login to ``http://localhost:8090``, then POSTs ``{"question_id": "q1"}`` to
``/api/chat/quick`` with the bearer token and prints the ``response`` text. Any exception is
printed. Runs at import time (module-level code).

Talks to a LIVE running API and therefore to its database. Not a pytest test.

Depends on:
    - ``json``, ``urllib.request``: standard-library HTTP client; no project modules.

Used by:
    - No importers; run manually (``python scripts/test_quick.py``).

Notes:
    - The login payload uses the legacy ``user_id`` shape; the current endpoint expects
      ``client_id``, ``username`` and ``password``.
"""

import json
import urllib.request

try:
    req = urllib.request.Request(
        "http://localhost:8090/api/auth/login",
        data=json.dumps({"user_id": "0104", "password": "abc"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    resp = urllib.request.urlopen(req)
    token = json.loads(resp.read().decode("utf-8"))["access_token"]

    req2 = urllib.request.Request(
        "http://localhost:8090/api/chat/quick",
        data=json.dumps({"question_id": "q1"}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    resp2 = urllib.request.urlopen(req2)
    print(json.loads(resp2.read().decode("utf-8"))["response"])
except Exception as e:
    print(e)
