"""Tests for ``AuthService.login``: credentials, branch scope, lockout and tenant separation.

Covers: head-office users get all branches and branch users exactly their rights; a requested
branch can narrow but never widen the session, malformed branch codes are refused; users without
rights or with too many branches (``MAX_BRANCHES_IN_TOKEN``) cannot log in; every credential failure
(wrong password, unknown user or client, inactive user or client, malformed client id) raises the
same ``InvalidCredentialsError``; the same username at two clients is two people; the token carries
the client taken from the directory; lockout applies per client and username, even with the right
password, and success clears the failure count; a directory outage is not reported as bad
credentials.

Production modules under test: ``app.auth.login_service`` (``AuthService``), ``app.auth.scope``,
``app.auth.errors`` and ``app.auth.token_service``.

Depends on:
    - ``app.auth.directory``, ``app.auth.errors``, ``app.auth.models``, ``app.auth.scope``,
      ``app.auth.token_service``: types and rules under test.
    - ``tests.auth_support``: in-memory directory, throttle and service builder.

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest

from app.auth.directory import ClientRecord
from app.auth.errors import (
    BranchNotPermittedError,
    DirectoryUnavailableError,
    InvalidCredentialsError,
    TooManyAttemptsError,
    TooManyBranchesError,
)
from app.auth.models import AccessScope
from app.auth.scope import MAX_BRANCHES_IN_TOKEN
from app.auth.token_service import TokenService
from tests.auth_support import (
    PASSWORD,
    InMemoryThrottle,
    InMemoryUserDirectory,
    build_auth_service,
    make_user,
    token_settings,
)


class LoginTests(unittest.TestCase):
    """Login behaviour of ``AuthService`` against the in-memory directory and throttle."""

    def setUp(self) -> None:
        self.throttle = InMemoryThrottle(max_failures=3)
        self.service = build_auth_service(throttle=self.throttle)

    def test_head_office_user_gets_every_branch(self) -> None:
        principal = self.service.login("bank-a", "sita", PASSWORD).principal
        self.assertEqual(
            (principal.client_id, principal.scope, principal.branches),
            ("bank-a", AccessScope.ALL, ()),
        )

    def test_branch_user_gets_exactly_their_rights(self) -> None:
        principal = self.service.login("bank-a", "ram", PASSWORD).principal
        self.assertEqual(
            (principal.scope, principal.branches), (AccessScope.BRANCHES, ("014", "022"))
        )

    def test_requested_branch_narrows_the_session(self) -> None:
        narrowed = self.service.login("bank-a", "ram", PASSWORD, "022").principal
        self.assertEqual(narrowed.branches, ("022",))
        head_narrowed = self.service.login("bank-a", "sita", PASSWORD, "014").principal
        self.assertEqual(
            (head_narrowed.scope, head_narrowed.branches), (AccessScope.BRANCHES, ("014",))
        )

    def test_requested_branch_cannot_widen_the_session(self) -> None:
        with self.assertRaises(BranchNotPermittedError):
            self.service.login("bank-a", "ram", PASSWORD, "031")

    def test_malformed_branch_is_refused(self) -> None:
        for bad in ("0 14", "014;DROP", "x" * 11):
            with self.assertRaises(BranchNotPermittedError, msg=bad):
                self.service.login("bank-a", "sita", PASSWORD, bad)

    def test_user_without_rights_cannot_log_in(self) -> None:
        with self.assertRaises(BranchNotPermittedError):
            self.service.login("bank-a", "norights", PASSWORD)

    def test_too_many_listed_branches_is_refused(self) -> None:
        many = tuple(f"{i:03d}" for i in range(MAX_BRANCHES_IN_TOKEN + 1))
        directory = InMemoryUserDirectory(
            [ClientRecord("bank-a", True)], [make_user(branches=many)]
        )
        with self.assertRaises(TooManyBranchesError):
            build_auth_service(directory=directory).login("bank-a", "sita", PASSWORD)

    def test_all_credential_failures_look_the_same(self) -> None:
        attempts = [
            ("bank-a", "sita", "wrong password"),
            ("bank-a", "nobody", PASSWORD),
            ("no-such-bank", "sita", PASSWORD),
            ("bank-a", "gone", PASSWORD),  # inactive user
            ("bank-off", "ghost", PASSWORD),  # inactive client
            ("bad client!", "sita", PASSWORD),
        ]
        for client, user, password in attempts:
            with self.assertRaises(InvalidCredentialsError, msg=f"{client}/{user}"):
                self.service.login(client, user, password)

    def test_same_username_at_two_clients_is_two_people(self) -> None:
        a = self.service.login("bank-a", "ram", PASSWORD).principal
        b = self.service.login("bank-b", "ram", PASSWORD).principal
        self.assertEqual((a.client_id, a.user_id, a.branches), ("bank-a", "A-0093", ("014", "022")))
        self.assertEqual((b.client_id, b.user_id, b.branches), ("bank-b", "B-0093", ("501",)))

    def test_branch_of_another_client_is_not_accepted(self) -> None:
        with self.assertRaises(BranchNotPermittedError):
            self.service.login("bank-b", "ram", PASSWORD, "014")

    def test_token_carries_the_client_from_the_directory(self) -> None:
        result = self.service.login("bank-b", "ram", PASSWORD)
        verified = TokenService(token_settings()).verify(result.token.access_token)
        self.assertEqual((verified.client_id, verified.user_id), ("bank-b", "B-0093"))

    def test_lockout_after_repeated_failures_even_with_the_right_password(self) -> None:
        for _ in range(3):
            with self.assertRaises(InvalidCredentialsError):
                self.service.login("bank-a", "ram", "wrong")
        with self.assertRaises(TooManyAttemptsError) as raised:
            self.service.login("bank-a", "ram", PASSWORD)
        self.assertGreater(raised.exception.retry_after_seconds, 0)

    def test_lockout_is_per_client_and_username(self) -> None:
        for _ in range(3):
            with self.assertRaises(InvalidCredentialsError):
                self.service.login("bank-a", "ram", "wrong")
        self.assertEqual(
            self.service.login("bank-b", "ram", PASSWORD).principal.client_id, "bank-b"
        )

    def test_success_clears_the_failure_count(self) -> None:
        for _ in range(2):
            with self.assertRaises(InvalidCredentialsError):
                self.service.login("bank-a", "ram", "wrong")
        self.service.login("bank-a", "ram", PASSWORD)
        self.assertEqual(self.throttle.failures, {})

    def test_directory_outage_is_not_reported_as_bad_credentials(self) -> None:
        class Broken:
            def find_client(self, client_id):
                raise DirectoryUnavailableError("down")

            def find_user(self, client_id, username):
                raise DirectoryUnavailableError("down")

        with self.assertRaises(DirectoryUnavailableError):
            build_auth_service(directory=Broken()).login("bank-a", "sita", PASSWORD)


if __name__ == "__main__":
    unittest.main()
