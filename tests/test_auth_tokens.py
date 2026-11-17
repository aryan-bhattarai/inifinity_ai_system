"""Tests for the password hasher, access-token signing/verification and token settings.

Covers: scrypt hashing round trip, per-hash salts, malformed hashes never verify
(``PasswordHasherTests``); JWT issue/verify keeps client, scope and session, ALL scope has no
branch list, and tampered, foreign-key, expired, wrong audience or issuer, unsigned,
wrong-algorithm, no-client, no-session, scope/branch-inconsistent and garbage tokens are rejected
(``TokenServiceTests``); settings
validation: production without a key refuses to start, development gets a random key, short shared
secrets and unsupported or asymmetric-without-public-key algorithms are refused
(``TokenSettingsTests``).

Production modules under test: ``app.auth.password``, ``app.auth.token_service``
(``TokenService``, ``build_token_settings``), ``app.auth.models``, ``app.auth.errors``.

Depends on:
    - ``app.auth.errors``, ``app.auth.models``, ``app.auth.password``, ``app.auth.token_service``,
      ``app.config``: code under test and ``Settings`` (built without an env file).
    - ``tests.auth_support``: ``TEST_KEY`` and ``token_settings``.
    - ``jwt``: used to forge and decode tokens.

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest
from datetime import datetime, timedelta, timezone

import jwt

from app.auth.errors import AuthConfigurationError, InvalidTokenError
from app.auth.models import AccessScope, Principal
from app.auth.password import ScryptPasswordHasher
from app.auth.token_service import TokenService, build_token_settings
from app.config import Settings
from tests.auth_support import TEST_KEY, token_settings

PRINCIPAL = Principal("bank-a", "A-0093", "Ram", AccessScope.BRANCHES, ("014", "022"), "s-1")
HEAD = Principal("bank-a", "sita", "Sita", AccessScope.ALL, (), "s-2")


def settings(**overrides) -> Settings:
    """Build production-mode ``Settings`` with the test key, ignoring any ``.env`` file."""
    values = dict(LANGCHAIN_PROJECT="test", APP_ENV="production", JWT_SIGNING_KEY=TEST_KEY)
    values.update(overrides)
    return Settings(_env_file=None, **values)


class PasswordHasherTests(unittest.TestCase):
    """Behaviour of ``ScryptPasswordHasher``."""

    def setUp(self) -> None:
        self.hasher = ScryptPasswordHasher()

    def test_round_trip_and_wrong_password(self) -> None:
        stored = self.hasher.hash("s3cret")
        self.assertTrue(self.hasher.verify("s3cret", stored))
        self.assertFalse(self.hasher.verify("S3cret", stored))

    def test_same_password_gets_different_salts(self) -> None:
        self.assertNotEqual(self.hasher.hash("x"), self.hasher.hash("x"))

    def test_malformed_hash_never_verifies(self) -> None:
        for bad in ("", "plain", "scrypt$1$2", "md5$a$b$c$d$e", "scrypt$x$8$1$!!$!!"):
            self.assertFalse(self.hasher.verify("x", bad), bad)


class TokenServiceTests(unittest.TestCase):
    """Issue and verify behaviour of ``TokenService``, including rejection of forged tokens."""

    def setUp(self) -> None:
        self.service = TokenService(token_settings())

    def test_round_trip_keeps_client_and_scope(self) -> None:
        issued = self.service.issue(PRINCIPAL)
        self.assertEqual(self.service.verify(issued.access_token), PRINCIPAL)
        self.assertEqual(issued.expires_in, 900)

    def test_all_branch_scope_round_trips_with_no_branch_list(self) -> None:
        self.assertEqual(self.service.verify(self.service.issue(HEAD).access_token), HEAD)

    def test_edited_payload_is_rejected(self) -> None:
        header, _, signature = self.service.issue(PRINCIPAL).access_token.split(".")
        forged_payload = jwt.utils.base64url_encode(
            b'{"tid":"bank-b","sub":"A-0093","scope":"ALL","brs":[]}'
        ).decode()
        with self.assertRaises(InvalidTokenError):
            self.service.verify(f"{header}.{forged_payload}.{signature}")

    def test_token_signed_with_another_key_is_rejected(self) -> None:
        other = TokenService(token_settings(signing_key="x" * 40, verifying_key="x" * 40))
        with self.assertRaises(InvalidTokenError):
            self.service.verify(other.issue(PRINCIPAL).access_token)

    def test_expired_token_is_rejected(self) -> None:
        expired = TokenService(token_settings(ttl_seconds=-60)).issue(PRINCIPAL)
        with self.assertRaises(InvalidTokenError):
            self.service.verify(expired.access_token)

    def test_wrong_audience_and_issuer_are_rejected(self) -> None:
        for override in ({"audience": "other-app"}, {"issuer": "someone-else"}):
            foreign = TokenService(token_settings(**override)).issue(PRINCIPAL)
            with self.assertRaises(InvalidTokenError, msg=str(override)):
                self.service.verify(foreign.access_token)

    def test_unsigned_token_is_rejected(self) -> None:
        now = datetime.now(timezone.utc)
        unsigned = jwt.encode(
            {
                "iss": "infinity-api",
                "aud": "infinity-chat",
                "sub": "u",
                "tid": "bank-b",
                "scope": "ALL",
                "brs": [],
                "iat": now,
                "exp": now + timedelta(minutes=5),
            },
            key=None,
            algorithm="none",
        )
        with self.assertRaises(InvalidTokenError):
            self.service.verify(unsigned)

    def test_other_signing_algorithm_is_rejected(self) -> None:
        now = datetime.now(timezone.utc)
        hs512 = jwt.encode(
            {
                "iss": "infinity-api",
                "aud": "infinity-chat",
                "sub": "u",
                "tid": "bank-b",
                "scope": "ALL",
                "brs": [],
                "iat": now,
                "exp": now + timedelta(minutes=5),
            },
            TEST_KEY,
            algorithm="HS512",
        )
        with self.assertRaises(InvalidTokenError):
            self.service.verify(hs512)

    def test_token_without_client_claim_is_rejected(self) -> None:
        now = datetime.now(timezone.utc)
        no_tid = jwt.encode(
            {
                "iss": "infinity-api",
                "aud": "infinity-chat",
                "sub": "u",
                "scope": "ALL",
                "iat": now,
                "exp": now + timedelta(minutes=5),
            },
            TEST_KEY,
            algorithm="HS256",
        )
        with self.assertRaises(InvalidTokenError):
            self.service.verify(no_tid)

    def test_inconsistent_scope_and_branches_are_rejected(self) -> None:
        now = datetime.now(timezone.utc)
        for scope, brs in (("ALL", ["014"]), ("BRANCHES", []), ("EVERYTHING", [])):
            token = jwt.encode(
                {
                    "iss": "infinity-api",
                    "aud": "infinity-chat",
                    "sub": "u",
                    "tid": "bank-a",
                    "scope": scope,
                    "brs": brs,
                    "sid": "s-1",
                    "iat": now,
                    "exp": now + timedelta(minutes=5),
                },
                TEST_KEY,
                algorithm="HS256",
            )
            with self.assertRaises(InvalidTokenError, msg=scope):
                self.service.verify(token)

    def test_token_without_a_login_session_is_rejected(self) -> None:
        now = datetime.now(timezone.utc)
        for sid in (None, ""):
            claims = {
                "iss": "infinity-api",
                "aud": "infinity-chat",
                "sub": "u",
                "tid": "bank-a",
                "scope": "ALL",
                "brs": [],
                "iat": now,
                "exp": now + timedelta(minutes=5),
            }
            if sid is not None:
                claims["sid"] = sid
            with self.assertRaises(InvalidTokenError, msg=repr(sid)):
                self.service.verify(jwt.encode(claims, TEST_KEY, algorithm="HS256"))

    def test_a_principal_without_a_session_gets_no_token(self) -> None:
        with self.assertRaises(ValueError):
            self.service.issue(Principal("bank-a", "u", "U", AccessScope.ALL))

    def test_garbage_is_rejected(self) -> None:
        for bad in ("", "abc", "a.b.c"):
            with self.assertRaises(InvalidTokenError):
                self.service.verify(bad)


class TokenSettingsTests(unittest.TestCase):
    """Validation rules of ``build_token_settings`` for each environment and algorithm."""

    def test_valid_configuration(self) -> None:
        self.assertEqual(build_token_settings(settings()).algorithm, "HS256")

    def test_missing_key_outside_development_refuses_to_start(self) -> None:
        with self.assertRaises(AuthConfigurationError):
            build_token_settings(settings(JWT_SIGNING_KEY=""))

    def test_missing_key_in_development_uses_a_random_key(self) -> None:
        first = build_token_settings(settings(JWT_SIGNING_KEY="", APP_ENV="development"))
        second = build_token_settings(settings(JWT_SIGNING_KEY="", APP_ENV="development"))
        self.assertGreaterEqual(len(first.signing_key), 32)
        self.assertNotEqual(first.signing_key, second.signing_key)

    def test_short_shared_secret_is_refused(self) -> None:
        with self.assertRaises(AuthConfigurationError):
            build_token_settings(settings(JWT_SIGNING_KEY="short"))

    def test_unsupported_algorithm_is_refused(self) -> None:
        for algorithm in ("none", "HS1", ""):
            with self.assertRaises(AuthConfigurationError, msg=algorithm):
                build_token_settings(settings(JWT_ALGORITHM=algorithm))

    def test_asymmetric_algorithm_needs_a_verifying_key(self) -> None:
        with self.assertRaises(AuthConfigurationError):
            build_token_settings(settings(JWT_ALGORITHM="RS256"))


if __name__ == "__main__":
    unittest.main()
