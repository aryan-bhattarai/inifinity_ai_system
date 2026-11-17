"""Tests for refresh-token rotation, session limits, revocation and the Redis session store.

Covers the refresh flow (limited life; only the hash of the token is stored; new tokens for the
same identity; each refresh token works once; reusing an old token ends the whole session family;
sessions are independent; unknown tokens rejected; no renewal past the maximum session age;
deactivated users and clients cannot renew; changed branch rights apply at renewal; login narrowing
and head-office scope survive renewals; a directory outage does not burn the token; logout ends the
session, including rotated tokens), the ``RedisRefreshTokenStore`` contract (peek does not consume,
consume is once-only and reports reuse, reuse revokes the family, TTLs, an unavailable Redis raises
``SessionStoreUnavailableError`` rather than falling back) and login failing when the session store
is down.

Production modules under test: ``app.auth.refresh_service``, ``app.auth.refresh_store``,
``app.auth.login_service``.

Depends on:
    - ``app.auth.directory``, ``app.auth.errors``, ``app.auth.models``, ``app.auth.refresh_store``,
      ``app.auth.token_service``: types and rules under test.
    - ``tests.auth_support``: ``FakeRedis``, ``FakeClock``, directory and service builders.
    - ``redis``: ``RedisError`` used to simulate an outage.

Used by:
    - pytest / ``unittest`` discovery.
"""

import dataclasses
import unittest
from unittest.mock import patch

import redis

from app.auth.directory import ClientRecord
from app.auth.errors import (
    DirectoryUnavailableError,
    InvalidRefreshTokenError,
    SessionStoreUnavailableError,
)
from app.auth.models import AccessScope
from app.auth.refresh_store import (
    ConsumeOutcome,
    RedisRefreshTokenStore,
    RefreshSession,
    hash_refresh_token,
)
from app.auth.token_service import TokenService
from tests.auth_support import (
    PASSWORD,
    REFRESH_TTL,
    SESSION_MAX,
    FakeClock,
    FakeRedis,
    InMemoryBranchCatalog,
    build_auth_service,
    default_directory,
    make_user,
    token_settings,
)


class RefreshFlowTests(unittest.TestCase):
    """Refresh and logout behaviour of the auth services with a fake Redis and a fake clock."""

    def setUp(self) -> None:
        self.redis = FakeRedis()
        self.clock = FakeClock()
        self.directory = default_directory()
        self.service = build_auth_service(self.directory, redis=self.redis, clock=self.clock)

    def login(self, username="ram", branch_id=None):
        """Log in as ``username`` at ``bank-a`` and return the result."""
        return self.service.login("bank-a", username, PASSWORD, branch_id)

    def test_login_issues_a_refresh_token_with_a_limited_life(self) -> None:
        refresh = self.login().refresh
        self.assertGreater(len(refresh.token), 40)
        self.assertEqual(refresh.expires_in, REFRESH_TTL)

    def test_only_the_hash_of_the_refresh_token_is_stored(self) -> None:
        token = self.login().refresh.token
        self.assertNotIn(token, " ".join(self.redis.values))
        self.assertIn(f"auth:refresh:{hash_refresh_token(token)}", self.redis.values)

    def test_refresh_returns_new_tokens_for_the_same_identity(self) -> None:
        first = self.login()
        renewed = self.service.refresh(first.refresh.token)
        self.assertEqual(renewed.principal, first.principal)
        self.assertNotEqual(renewed.refresh.token, first.refresh.token)
        verified = TokenService(token_settings()).verify(renewed.token.access_token)
        self.assertEqual((verified.client_id, verified.user_id), ("bank-a", "A-0093"))

    def test_a_refresh_token_works_only_once(self) -> None:
        first = self.login()
        self.service.refresh(first.refresh.token)
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(first.refresh.token)

    def test_reusing_an_old_token_ends_the_whole_session(self) -> None:
        first = self.login()
        second = self.service.refresh(first.refresh.token)
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(first.refresh.token)  # replay of the used token
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(second.refresh.token)  # the legitimate holder is cut off too

    def test_sessions_are_independent(self) -> None:
        a = self.login()
        b = self.login()
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh("not-a-real-token-" + "x" * 30)
        self.service.refresh(a.refresh.token)
        self.service.refresh(b.refresh.token)

    def test_unknown_token_is_rejected(self) -> None:
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh("never-issued-" + "x" * 40)

    def test_a_session_cannot_be_renewed_past_its_maximum_age(self) -> None:
        token = self.login().refresh.token
        self.clock.advance(SESSION_MAX - 10)
        token = self.service.refresh(token).refresh.token
        self.clock.advance(11)
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(token)

    def test_the_last_refresh_token_cannot_outlive_the_session(self) -> None:
        token = self.login().refresh.token
        self.clock.advance(SESSION_MAX - 100)
        renewed = self.service.refresh(token)
        self.assertEqual(renewed.refresh.expires_in, 100)

    def test_deactivated_user_cannot_renew(self) -> None:
        token = self.login().refresh.token
        self.directory._users[("bank-a", "ram")] = dataclasses.replace(
            self.directory._users[("bank-a", "ram")], is_active=False
        )
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(token)

    def test_deactivated_client_cannot_renew(self) -> None:
        token = self.login().refresh.token
        self.directory._clients["bank-a"] = ClientRecord("bank-a", False)
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(token)

    def test_revoked_branch_rights_take_effect_at_renewal(self) -> None:
        token = self.login(branch_id="022").refresh.token
        self.directory._users[("bank-a", "ram")] = make_user(
            "bank-a", "ram", user_id="A-0093", branches=("014",)
        )
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(token)

    def test_reduced_rights_apply_to_the_new_token(self) -> None:
        token = self.login().refresh.token
        self.directory._users[("bank-a", "ram")] = make_user(
            "bank-a", "ram", user_id="A-0093", branches=("014",)
        )
        renewed = self.service.refresh(token)
        self.assertEqual(renewed.principal.branches, ("014",))

    def test_login_narrowing_is_kept_across_renewals(self) -> None:
        token = self.login("sita", branch_id="014").refresh.token
        renewed = self.service.refresh(token)
        self.assertEqual(
            (renewed.principal.scope, renewed.principal.branches), (AccessScope.BRANCHES, ("014",))
        )

    def test_a_closed_branch_ends_the_narrowed_session_at_renewal(self) -> None:
        branches = InMemoryBranchCatalog()
        service = build_auth_service(self.directory, redis=self.redis, branches=branches)
        token = service.login("bank-a", "sita", PASSWORD, "014").refresh.token
        branches.open_branches.discard("014")
        with self.assertRaises(InvalidRefreshTokenError):
            service.refresh(token)

    def test_renewed_access_tokens_stay_in_the_login_session(self) -> None:
        first = self.login()
        renewed = self.service.refresh(first.refresh.token)
        self.assertTrue(first.principal.session_id)
        self.assertEqual(renewed.principal.session_id, first.principal.session_id)
        self.assertNotEqual(self.login().principal.session_id, first.principal.session_id)

    def test_head_office_scope_is_kept_across_renewals(self) -> None:
        renewed = self.service.refresh(self.login("sita").refresh.token)
        self.assertEqual(
            (renewed.principal.scope, renewed.principal.branches), (AccessScope.ALL, ())
        )

    def test_directory_outage_does_not_burn_the_refresh_token(self) -> None:
        token = self.login().refresh.token
        with patch.object(
            self.directory, "find_client", side_effect=DirectoryUnavailableError("down")
        ):
            with self.assertRaises(DirectoryUnavailableError):
                self.service.refresh(token)
        self.service.refresh(token)  # still usable once the directory is back

    def test_logout_ends_the_session(self) -> None:
        token = self.login().refresh.token
        self.service.logout(token)
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(token)

    def test_logout_also_cuts_off_a_rotated_token(self) -> None:
        first = self.login()
        second = self.service.refresh(first.refresh.token)
        self.service.logout(first.refresh.token)  # old token still identifies the session
        with self.assertRaises(InvalidRefreshTokenError):
            self.service.refresh(second.refresh.token)

    def test_logout_with_an_unknown_token_is_harmless(self) -> None:
        self.service.logout("never-issued-" + "x" * 40)

    def test_logout_of_one_session_leaves_others_alone(self) -> None:
        a, b = self.login(), self.login()
        self.service.logout(a.refresh.token)
        self.service.refresh(b.refresh.token)


class RefreshStoreTests(unittest.TestCase):
    """Contract tests for ``RedisRefreshTokenStore`` over ``FakeRedis``."""

    def setUp(self) -> None:
        self.redis = FakeRedis()
        self.store = RedisRefreshTokenStore(self.redis, SESSION_MAX)
        self.session = RefreshSession("fam-1", "bank-a", "ram", None, 1)

    def test_peek_does_not_use_the_token_up(self) -> None:
        self.store.save("h1", self.session, 60)
        self.assertEqual(self.store.peek("h1"), self.session)
        self.assertEqual(self.store.peek("h1"), self.session)

    def test_consume_is_once_only_and_a_second_use_reports_reuse(self) -> None:
        self.store.save("h1", self.session, 60)
        self.assertEqual(self.store.consume("h1").outcome, ConsumeOutcome.VALID)
        self.assertEqual(self.store.consume("h1").outcome, ConsumeOutcome.REUSED)

    def test_reuse_revokes_tokens_of_the_same_family(self) -> None:
        self.store.save("old", self.session, 60)
        self.store.save("new", self.session, 60)
        self.store.consume("old")
        self.store.consume("old")  # reuse
        self.assertIsNone(self.store.peek("new"))
        self.assertEqual(self.store.consume("new").outcome, ConsumeOutcome.UNKNOWN)

    def test_other_families_are_not_affected_by_a_revocation(self) -> None:
        other = dataclasses.replace(self.session, family_id="fam-2")
        self.store.save("a", self.session, 60)
        self.store.save("b", other, 60)
        self.store.revoke("a")
        self.assertEqual(self.store.peek("b"), other)

    def test_tokens_expire_with_the_ttl_given(self) -> None:
        self.store.save("h1", self.session, 77)
        self.assertEqual(self.redis.expiry["auth:refresh:h1"], 77)

    def test_unavailable_redis_is_an_error_not_a_fallback(self) -> None:
        class Broken:
            def __getattr__(self, name):
                def fail(*args, **kwargs):
                    raise redis.RedisError("down")

                return fail

        store = RedisRefreshTokenStore(Broken(), SESSION_MAX)
        for call in (
            lambda: store.save("h", self.session, 1),
            lambda: store.peek("h"),
            lambda: store.consume("h"),
            lambda: store.revoke("h"),
        ):
            with self.assertRaises(SessionStoreUnavailableError):
                call()


class LoginWithoutSessionStoreTests(unittest.TestCase):
    """Login must fail closed when the session store cannot be written."""

    def test_login_fails_when_the_session_store_is_down(self) -> None:
        class Broken:
            def set(self, *args, **kwargs):
                raise redis.RedisError("down")

        service = build_auth_service(redis=Broken())
        with self.assertRaises(SessionStoreUnavailableError):
            service.login("bank-a", "sita", PASSWORD)


if __name__ == "__main__":
    unittest.main()
