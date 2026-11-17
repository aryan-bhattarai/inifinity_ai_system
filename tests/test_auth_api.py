"""HTTP-level tests of login, token use, refresh and logout through the real FastAPI app.

Covers: ``POST /api/auth/login`` (token with client and scope claims, head-office versus branch
scope, identical answers for wrong password and unknown user, required password, legacy
``user_id``-only login rejected with 422, branch outside rights or not existing 403, lockout 429
with ``Retry-After``, directory outage 503); protected-route access (missing, forged, expired
tokens are 401; a token cannot name another client through ``X-Client-Id``; the user context comes
only from the token; session store outage 503); ``POST /api/auth/refresh`` (rotation, replay ends
the session and its access tokens, access token is not a refresh token, malformed input 422,
session store outage 503); and ``POST /api/auth/logout`` (ends the access token too, other
sessions survive).

Production modules under test: ``app.api.main`` (routes), ``app.api.auth`` (``get_current_user``),
``app.auth.factory`` (dependency providers, overridden here), ``app.auth.token_service`` and
the auth services built by ``tests.auth_support``.

Depends on:
    - ``app.api.main``: the FastAPI app, driven with ``TestClient``.
    - ``app.auth.errors``, ``app.auth.factory``, ``app.auth.token_service``: errors injected and
      dependencies overridden.
    - ``tests.auth_support``: fake Redis, directory, throttle and ``build_auth_service``.
    - ``fastapi.testclient``, ``jwt``: client and token inspection/forging.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - Uses in-memory fakes only; no database, Redis or Guard server is contacted.
"""

import unittest
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient

from app.auth.errors import DirectoryUnavailableError, SessionStoreUnavailableError
from app.auth.factory import get_auth_service, get_session_store, get_token_service
from app.auth.token_service import TokenService
from tests.auth_support import (
    PASSWORD,
    InMemoryThrottle,
    build_auth_service,
    token_settings,
)

LOGIN = "/api/auth/login"
REFRESH = "/api/auth/refresh"
LOGOUT = "/api/auth/logout"
PROTECTED = "/api/chat/quick-questions"


class AuthApiTests(unittest.TestCase):
    """Drives the real app with auth dependencies overridden by in-memory services."""

    @classmethod
    def setUpClass(cls) -> None:
        from app.api import main

        cls.main = main
        cls.tokens = TokenService(token_settings())

    def setUp(self) -> None:
        self.throttle = InMemoryThrottle(max_failures=3)
        self.service = build_auth_service(throttle=self.throttle, tokens=self.tokens)
        app = self.main.app
        app.dependency_overrides[get_auth_service] = lambda: self.service
        app.dependency_overrides[get_token_service] = lambda: self.tokens
        app.dependency_overrides[get_session_store] = lambda: self.service._sessions._store
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def login(self, client_id="bank-a", username="ram", password=PASSWORD, **extra):
        """POST a login request; extra fields such as ``branch_id`` are merged into the body."""
        return self.client.post(
            LOGIN,
            json={"client_id": client_id, "username": username, "password": password, **extra},
        )

    def bearer(self, response) -> dict:
        """Build the ``Authorization`` header from a login response."""
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    # --- login ---

    def test_login_returns_a_token_with_client_and_scope(self) -> None:
        response = self.login()
        body = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            (
                body["client_id"],
                body["user_id"],
                body["scope"],
                body["allowed_branches"],
                body["expires_in"],
            ),
            ("bank-a", "A-0093", "BRANCHES", ["014", "022"], 900),
        )
        claims = jwt.decode(body["access_token"], options={"verify_signature": False})
        self.assertEqual((claims["tid"], claims["sub"]), ("bank-a", "A-0093"))

    def test_head_office_login_has_all_branch_scope(self) -> None:
        body = self.login(username="sita").json()
        self.assertEqual((body["scope"], body["allowed_branches"]), ("ALL", []))

    def test_wrong_password_and_unknown_user_get_the_same_answer(self) -> None:
        wrong = self.login(password="nope")
        unknown = self.login(username="nobody")
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(wrong.json(), unknown.json())

    def test_password_is_required(self) -> None:
        self.assertEqual(
            self.client.post(LOGIN, json={"client_id": "bank-a", "username": "ram"}).status_code,
            422,
        )
        self.assertEqual(self.login(password="").status_code, 422)

    def test_user_id_only_login_is_no_longer_possible(self) -> None:
        self.assertEqual(self.client.post(LOGIN, json={"user_id": "sita"}).status_code, 422)

    def test_branch_outside_rights_is_forbidden(self) -> None:
        self.assertEqual(self.login(branch_id="031").status_code, 403)

    def test_all_branch_user_cannot_narrow_to_a_branch_that_does_not_exist(self) -> None:
        self.assertEqual(self.login(username="sita", branch_id="999").status_code, 403)
        self.assertEqual(self.login(username="sita", branch_id="014").status_code, 200)

    def test_lockout_returns_429_with_retry_after(self) -> None:
        for _ in range(3):
            self.assertEqual(self.login(password="nope").status_code, 401)
        locked = self.login()
        self.assertEqual(locked.status_code, 429)
        self.assertIn("Retry-After", locked.headers)

    def test_directory_outage_is_503(self) -> None:
        with patch.object(
            self.service._directory, "find_client", side_effect=DirectoryUnavailableError("down")
        ):
            self.assertEqual(self.login().status_code, 503)

    # --- using the token ---

    def test_protected_route_needs_a_token(self) -> None:
        response = self.client.get(PROTECTED)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    def test_valid_token_is_accepted(self) -> None:
        self.assertEqual(
            self.client.get(PROTECTED, headers=self.bearer(self.login())).status_code, 200
        )

    def test_edited_token_is_rejected(self) -> None:
        token = self.login().json()["access_token"]
        header, _, signature = token.split(".")
        forged = jwt.utils.base64url_encode(
            b'{"tid":"bank-b","sub":"B-0093","scope":"ALL"}'
        ).decode()
        response = self.client.get(
            PROTECTED, headers={"Authorization": f"Bearer {header}.{forged}.{signature}"}
        )
        self.assertEqual(response.status_code, 401)

    def test_expired_token_is_rejected(self) -> None:
        expired = TokenService(token_settings(ttl_seconds=-60))
        principal = self.service.login("bank-a", "ram", PASSWORD).principal
        headers = {"Authorization": f"Bearer {expired.issue(principal).access_token}"}
        self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 401)

    def test_token_for_one_client_cannot_name_another(self) -> None:
        headers = {**self.bearer(self.login(client_id="bank-a")), "X-Client-Id": "bank-b"}
        self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 403)

    def test_matching_client_header_is_fine(self) -> None:
        headers = {**self.bearer(self.login(client_id="bank-a")), "X-Client-Id": "BANK-A"}
        self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 200)

    def test_user_context_comes_from_the_token_only(self) -> None:
        from app.api.auth import get_current_user

        captured = {}

        def probe(user=self.main.Depends(get_current_user)):
            captured["user"] = user
            return {}

        self.main.app.add_api_route("/__probe", probe)
        try:
            self.client.get("/__probe", headers=self.bearer(self.login(client_id="bank-b")))
        finally:
            self.main.app.router.routes.pop()
        user = captured["user"]
        self.assertEqual(
            (user.client_id, user.user_id, user.allowed_branches), ("bank-b", "B-0093", ("501",))
        )
        self.assertFalse(user.all_branches)

    # --- refresh and logout ---

    def refresh(self, token):
        """POST ``/api/auth/refresh`` with the given refresh token."""
        return self.client.post(REFRESH, json={"refresh_token": token})

    def test_login_returns_a_refresh_token(self) -> None:
        body = self.login().json()
        self.assertGreater(len(body["refresh_token"]), 40)
        self.assertEqual(body["refresh_expires_in"], 3600)

    def test_refresh_returns_a_working_access_token_and_a_new_refresh_token(self) -> None:
        first = self.login().json()
        response = self.refresh(first["refresh_token"])
        self.assertEqual(response.status_code, 200)
        renewed = response.json()
        self.assertNotEqual(renewed["refresh_token"], first["refresh_token"])
        self.assertEqual((renewed["client_id"], renewed["user_id"]), ("bank-a", "A-0093"))
        headers = {"Authorization": f"Bearer {renewed['access_token']}"}
        self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 200)

    def test_refresh_needs_no_access_token(self) -> None:
        refresh_token = self.login().json()["refresh_token"]
        self.assertEqual(self.refresh(refresh_token).status_code, 200)

    def test_old_refresh_token_is_rejected_and_replay_ends_the_session(self) -> None:
        first = self.login().json()
        second = self.refresh(first["refresh_token"]).json()
        self.assertEqual(self.refresh(first["refresh_token"]).status_code, 401)
        self.assertEqual(self.refresh(second["refresh_token"]).status_code, 401)

    def test_bad_refresh_tokens_are_rejected(self) -> None:
        self.assertEqual(self.refresh("never-issued-" + "x" * 40).status_code, 401)
        self.assertEqual(self.refresh("short").status_code, 422)
        self.assertEqual(self.client.post(REFRESH, json={}).status_code, 422)

    def test_an_access_token_is_not_accepted_as_a_refresh_token(self) -> None:
        self.assertEqual(self.refresh(self.login().json()["access_token"]).status_code, 401)

    def test_logout_ends_the_session(self) -> None:
        refresh_token = self.login().json()["refresh_token"]
        self.assertEqual(
            self.client.post(LOGOUT, json={"refresh_token": refresh_token}).status_code, 204
        )
        self.assertEqual(self.refresh(refresh_token).status_code, 401)

    def test_logout_ends_the_access_token_too(self) -> None:
        body = self.login().json()
        headers = {"Authorization": f"Bearer {body['access_token']}"}
        self.client.post(LOGOUT, json={"refresh_token": body["refresh_token"]})
        self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 401)

    def test_refresh_token_replay_ends_the_access_tokens_of_the_session(self) -> None:
        first = self.login().json()
        renewed = self.refresh(first["refresh_token"]).json()
        self.refresh(first["refresh_token"])  # replay: theft detected, session revoked
        for access in (first["access_token"], renewed["access_token"]):
            headers = {"Authorization": f"Bearer {access}"}
            self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 401)

    def test_another_session_of_the_same_user_survives_a_logout(self) -> None:
        kept = self.login().json()
        ended = self.login().json()
        self.client.post(LOGOUT, json={"refresh_token": ended["refresh_token"]})
        headers = {"Authorization": f"Bearer {kept['access_token']}"}
        self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 200)

    def test_session_store_outage_on_a_protected_route_is_503(self) -> None:
        headers = self.bearer(self.login())
        store = self.service._sessions._store
        with patch.object(store, "is_revoked", side_effect=SessionStoreUnavailableError("down")):
            self.assertEqual(self.client.get(PROTECTED, headers=headers).status_code, 503)

    def test_logout_with_an_unknown_token_still_answers_204(self) -> None:
        response = self.client.post(LOGOUT, json={"refresh_token": "never-issued-" + "x" * 40})
        self.assertEqual(response.status_code, 204)

    def test_session_store_outage_is_503_on_login_and_refresh(self) -> None:
        refresh_token = self.login().json()["refresh_token"]
        store = self.service._sessions._store
        with patch.object(store, "save", side_effect=SessionStoreUnavailableError("down")):
            self.assertEqual(self.login().status_code, 503)
        with patch.object(store, "peek", side_effect=SessionStoreUnavailableError("down")):
            self.assertEqual(self.refresh(refresh_token).status_code, 503)


if __name__ == "__main__":
    unittest.main()
