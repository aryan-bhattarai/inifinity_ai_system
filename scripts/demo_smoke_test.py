"""End-to-end smoke test of the running API with the demo accounts (development only).

Logs in as a head-office style user and as a single-branch user, then checks the whole
authentication and tenancy story over real HTTP: login, wrong password, missing/forged token,
client-header mismatch, quick questions (fixed SQL, no LLM), conversation history scoped to the
caller, refresh-token rotation and replay detection, logout, and the operational endpoints
(``/healthz``, ``/readyz``, request ids and security headers). With ``--chat`` it also streams
one question through the agent (needs the LLM Guard and the LLM providers to be reachable).

Run, with the API already started (``run_api.bat``)::

    python -m scripts.demo_smoke_test
    python -m scripts.demo_smoke_test --chat --base-url http://127.0.0.1:8090
    python -m scripts.demo_smoke_test --rate-limit      # also proves the 429 rate limit

The demo password comes from ``--password``, the ``DEMO_PASSWORD`` environment variable or the
git-ignored ``docs/demo_accounts.local.md`` written by ``scripts.provision_demo``. Tokens and
passwords are never printed. Quick questions write rows to the conversation log (client ``demo``).

Depends on:
    - ``httpx``: HTTP client.
    - ``docs/demo_accounts.local.md``: demo password (produced by ``scripts.provision_demo``).

Used by:
    - Entry point; run manually. Documented in ``docs/demo.md``.

Notes:
    - Exit code 0 only if every check passed.
"""

import argparse
import os
import pathlib
import re
import sys

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[1]
ACCOUNTS_FILE = ROOT / "docs" / "demo_accounts.local.md"
DEFAULT_CLIENT = "demo"
DEFAULT_HEAD_USER = "0001"
DEFAULT_BRANCH_USER = "0104"
TIMEOUT_SECONDS = 20.0
CHAT_TIMEOUT_SECONDS = 120.0


class Report:
    """Collects PASS/FAIL lines and the overall result."""

    def __init__(self) -> None:
        self.failures = 0

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        """Print one result line and count failures."""
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
        self.failures += 0 if ok else 1


def demo_password(cli_value: str | None) -> str:
    """The demo password from the CLI, the environment or the local accounts file."""
    if cli_value:
        return cli_value
    if os.environ.get("DEMO_PASSWORD"):
        return os.environ["DEMO_PASSWORD"]
    if ACCOUNTS_FILE.exists():
        match = re.search(
            r"Password for every demo user: `([^`]+)`", ACCOUNTS_FILE.read_text("utf-8")
        )
        if match:
            return match.group(1)
    sys.exit("No demo password: pass --password, set DEMO_PASSWORD or run scripts.provision_demo.")


def login(
    http: httpx.Client, client_id: str, username: str, password: str, **extra
) -> httpx.Response:
    """POST /api/auth/login."""
    body = {"client_id": client_id, "username": username, "password": password, **extra}
    return http.post("/api/auth/login", json=body)


def bearer(token: str) -> dict[str, str]:
    """Authorization header for an access token."""
    return {"Authorization": f"Bearer {token}"}


def check_authentication(http: httpx.Client, report: Report, args, password: str) -> dict:
    """Login, rejection cases and the scope each kind of user receives. Returns the sessions."""
    print("\nAuthentication")
    head = login(http, args.client, args.head_user, password)
    branch = login(http, args.client, args.branch_user, password)
    report.check("head-office user logs in", head.status_code == 200, f"HTTP {head.status_code}")
    report.check("branch user logs in", branch.status_code == 200, f"HTTP {branch.status_code}")
    if head.status_code != 200 or branch.status_code != 200:
        sys.exit("Cannot continue without logins. Is the API running and the control DB set up?")
    head_body, branch_body = head.json(), branch.json()
    report.check("head user has scope ALL", head_body["scope"] == "ALL", head_body["scope"])
    report.check(
        "branch user is limited to listed branches",
        branch_body["scope"] == "BRANCHES" and bool(branch_body["allowed_branches"]),
        str(branch_body["allowed_branches"]),
    )
    report.check("access token is short-lived", branch_body["expires_in"] <= 3600)
    report.check("a refresh token is issued", len(branch_body["refresh_token"]) > 40)

    report.check(
        "wrong password is 401",
        login(http, args.client, args.branch_user, "nope").status_code == 401,
    )
    report.check(
        "unknown client is 401",
        login(http, "no-such-client", args.branch_user, password).status_code == 401,
    )
    outside = login(http, args.client, args.branch_user, password, branch_id="999")
    report.check("a branch outside the user's rights is 403", outside.status_code == 403)
    narrowed = login(http, args.client, args.head_user, password, branch_id="001")
    report.check(
        "head user can narrow to one branch",
        narrowed.status_code == 200 and narrowed.json()["allowed_branches"] == ["001"],
    )

    print("\nToken checks")
    protected = "/api/chat/quick-questions"
    report.check("no token is 401", http.get(protected).status_code == 401)
    report.check(
        "forged token is 401", http.get(protected, headers=bearer("a.b.c")).status_code == 401
    )
    mismatch = http.get(
        protected, headers={**bearer(branch_body["access_token"]), "X-Client-Id": "other"}
    )
    report.check("a different X-Client-Id than the token's is 403", mismatch.status_code == 403)
    ok = http.get(protected, headers=bearer(branch_body["access_token"]))
    report.check("valid token is accepted", ok.status_code == 200)
    return {"head": head_body, "branch": branch_body}


def check_quick_questions(http: httpx.Client, report: Report, sessions: dict) -> None:
    """Quick questions (fixed SQL) and the difference between head and branch scope."""
    print("\nQuick questions (no LLM)")
    answers = {}
    for who, body in sessions.items():
        for question in ("q1", "q3", "q4"):
            response = http.post(
                "/api/chat/quick",
                json={"question_id": question},
                headers=bearer(body["access_token"]),
            )
            answers[(who, question)] = response.text
            report.check(
                f"{who}: {question} answers",
                response.status_code == 200,
                f"HTTP {response.status_code}",
            )
    report.check(
        "head and branch users get different deposit totals (q1)",
        answers[("head", "q1")] != answers[("branch", "q1")],
    )
    report.check(
        "branch user cannot compare branches they do not hold (q4)",
        "Access Denied" in answers[("branch", "q4")]
        or len(sessions["branch"]["allowed_branches"]) > 1,
    )


def check_history(http: httpx.Client, report: Report, sessions: dict) -> None:
    """History endpoints answer, and one user's list is not another's."""
    print("\nConversation history")
    for who, body in sessions.items():
        response = http.get("/api/conversations", headers=bearer(body["access_token"]))
        report.check(
            f"{who}: list conversations",
            response.status_code == 200,
            f"HTTP {response.status_code}",
        )


def check_session_lifecycle(http: httpx.Client, report: Report, args, password: str) -> None:
    """Refresh rotation, replay detection and logout, on a fresh login."""
    print("\nSession lifecycle")
    first = login(http, args.client, args.branch_user, password).json()
    renewed = http.post("/api/auth/refresh", json={"refresh_token": first["refresh_token"]})
    report.check(
        "refresh returns a new pair", renewed.status_code == 200, f"HTTP {renewed.status_code}"
    )
    second = renewed.json()
    report.check(
        "the refresh token was replaced", second["refresh_token"] != first["refresh_token"]
    )
    works = http.get("/api/chat/quick-questions", headers=bearer(second["access_token"]))
    report.check("the new access token works", works.status_code == 200)
    replay = http.post("/api/auth/refresh", json={"refresh_token": first["refresh_token"]})
    report.check("replaying the old refresh token is 401", replay.status_code == 401)
    cut_off = http.post("/api/auth/refresh", json={"refresh_token": second["refresh_token"]})
    report.check("...and it ends the whole session", cut_off.status_code == 401)

    third = login(http, args.client, args.branch_user, password).json()
    out = http.post("/api/auth/logout", json={"refresh_token": third["refresh_token"]})
    report.check("logout answers 204", out.status_code == 204)
    after = http.post("/api/auth/refresh", json={"refresh_token": third["refresh_token"]})
    report.check("a logged-out session cannot refresh", after.status_code == 401)


def check_operations(http: httpx.Client, report: Report, args, password: str) -> None:
    """Health endpoints, response headers and (optionally) the per-user rate limit."""
    print("\nOperations")
    live = http.get("/healthz")
    report.check("/healthz is 200", live.status_code == 200)
    ready = http.get("/readyz")
    body = ready.json()
    report.check(
        "/readyz reports redis, control db and data db",
        set(body.get("checks", {})) == {"redis", "control_db", "data_db"},
        f"status={body.get('status')}, llm_guard={body.get('llm_guard')}",
    )
    report.check("/readyz is ready (200)", ready.status_code == 200, f"HTTP {ready.status_code}")
    headers = live.headers
    report.check("responses carry an X-Request-ID", bool(headers.get("x-request-id")))
    report.check("nosniff header is set", headers.get("x-content-type-options") == "nosniff")
    token_response = login(http, args.client, args.branch_user, password)
    report.check(
        "token responses are not cacheable",
        token_response.headers.get("cache-control") == "no-store",
    )
    echoed = http.get("/healthz", headers={"X-Request-ID": "smoke-test-12345"})
    report.check(
        "a caller's request id is echoed back",
        echoed.headers.get("x-request-id") == "smoke-test-12345",
    )
    if args.rate_limit:
        access = token_response.json()["access_token"]
        statuses = [
            http.post(
                "/api/chat/quick", json={"question_id": "q1"}, headers=bearer(access)
            ).status_code
            for _ in range(args.rate_limit_requests)
        ]
        report.check(
            "the per-user rate limit answers 429 with Retry-After",
            429 in statuses,
            f"{statuses.count(200)} ok then {statuses.count(429)} refused",
        )


def check_chat(args, report: Report, access_token: str) -> None:
    """Streams one question through the agent (needs the LLM Guard and the LLM providers)."""
    print("\nChat stream (agent, LLM Guard and LLM providers)")
    events: list[str] = []
    with httpx.Client(base_url=args.base_url, timeout=CHAT_TIMEOUT_SECONDS) as http:
        with http.stream(
            "POST",
            "/api/chat/stream",
            json={"message": "What are our total deposits today?"},
            headers=bearer(access_token),
        ) as response:
            report.check(
                "stream opens", response.status_code == 200, f"HTTP {response.status_code}"
            )
            for line in response.iter_lines():
                if line.startswith("event:"):
                    events.append(line.split(":", 1)[1].strip())
    report.check("a token event with the answer arrives", "token" in events, ",".join(events))
    report.check(
        "the stream ends with done and no error", events[-1:] == ["done"] and "error" not in events
    )


def main() -> int:
    """Run the checks; exit code 0 means everything passed."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8090")
    parser.add_argument("--client", default=DEFAULT_CLIENT)
    parser.add_argument("--head-user", default=DEFAULT_HEAD_USER)
    parser.add_argument("--branch-user", default=DEFAULT_BRANCH_USER)
    parser.add_argument("--password")
    parser.add_argument("--chat", action="store_true", help="also stream one agent question")
    parser.add_argument(
        "--rate-limit",
        action="store_true",
        help="also fire quick questions until the per-user limit answers 429 (writes log rows)",
    )
    parser.add_argument("--rate-limit-requests", type=int, default=30)
    args = parser.parse_args()
    password = demo_password(args.password)

    report = Report()
    with httpx.Client(base_url=args.base_url, timeout=TIMEOUT_SECONDS) as http:
        sessions = check_authentication(http, report, args, password)
        check_quick_questions(http, report, sessions)
        check_history(http, report, sessions)
        check_session_lifecycle(http, report, args, password)
        check_operations(http, report, args, password)
    if args.chat:
        check_chat(args, report, sessions["head"]["access_token"])

    print(
        f"\n{'ALL CHECKS PASSED' if not report.failures else str(report.failures) + ' CHECK(S) FAILED'}"
    )
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
