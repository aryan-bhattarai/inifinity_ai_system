"""In-memory fakes and builders shared by the authentication and tenancy tests.

Lets the auth tests run the real ``AuthService``, ``RefreshService``, ``TokenService`` and
``RedisRefreshTokenStore`` with no Redis server, no SQL Server and no wall clock. Constants:
``TEST_KEY`` (HS256 signing key), ``PASSWORD`` and its scrypt ``PASSWORD_HASH``, ``REFRESH_TTL``,
``SESSION_MAX`` and ``START_TIME`` (a fixed epoch second). Fakes and builders:

- ``FakeRedis``: dict-backed ``set``/``get``/``getdel``/``exists`` that remembers each key's expiry.
- ``FakeClock``: callable clock whose time only moves when ``advance`` is called.
- ``token_settings``: ``TokenSettings`` for a test issuer/audience, with per-test overrides.
- ``make_user``: a ``UserRecord`` with sensible defaults (client, branches, active flag, hash).
- ``InMemoryUserDirectory``: ``UserDirectory`` over lists of clients and users.
- ``InMemoryBranchCatalog``: ``BranchCatalog`` whose open branches are ``OPEN_BRANCHES``.
- ``InMemoryThrottle``: ``LoginThrottle`` that locks after N failures, with no expiry.
- ``default_directory``: two clients that both have a user named ``ram`` plus edge-case users.
- ``build_auth_service``: wires the real services around the fakes.

Depends on:
    - ``app.auth.directory``: ``ClientRecord``, ``UserDirectory``, ``UserRecord``.
    - ``app.auth.login_service``: ``AuthService`` under test.
    - ``app.auth.password``: ``ScryptPasswordHasher`` for the test password hash.
    - ``app.auth.refresh_service``: ``RefreshService`` wired into ``AuthService``.
    - ``app.auth.refresh_store``: ``RedisRefreshTokenStore`` driven by ``FakeRedis``.
    - ``app.auth.throttle``: ``LoginThrottle`` interface.
    - ``app.auth.token_service``: ``TokenService`` and ``TokenSettings``.

Used by:
    - ``tests.test_auth_api``, ``tests.test_auth_login``, ``tests.test_auth_refresh`` and
      ``tests.test_auth_tokens``.

Notes:
    - Test-only credentials; the key and password here must never be used outside tests.
"""

from app.auth.branch_catalog import BranchCatalog
from app.auth.directory import ClientRecord, UserDirectory, UserRecord
from app.auth.login_service import AuthService
from app.auth.password import ScryptPasswordHasher
from app.auth.refresh_service import RefreshService
from app.auth.refresh_store import RedisRefreshTokenStore
from app.auth.throttle import LoginThrottle
from app.auth.token_service import TokenService, TokenSettings

TEST_KEY = "unit-test-signing-key-0123456789-abcdef"
HASHER = ScryptPasswordHasher()
PASSWORD = "correct horse battery"
PASSWORD_HASH = HASHER.hash(PASSWORD)
REFRESH_TTL = 3600
SESSION_MAX = 43200
START_TIME = 1_800_000_000
OPEN_BRANCHES = ("001", "014", "022", "501")


class FakeRedis:
    """The Redis commands the refresh store needs, with the expiry given to each key."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.expiry: dict[str, int] = {}

    def set(self, key, value, ex=None):
        """Store ``value``; record ``ex`` as the key's expiry."""
        self.values[key] = value
        if ex is not None:
            self.expiry[key] = ex

    def get(self, key):
        """Return the stored value or None."""
        return self.values.get(key)

    def getdel(self, key):
        """Atomically return and remove the value (None if absent)."""
        return self.values.pop(key, None)

    def exists(self, key):
        """Return 1 if the key is stored, else 0."""
        return 1 if key in self.values else 0


class FakeClock:
    """Deterministic clock: call it for the time; move it with ``advance``."""

    def __init__(self, now: float = START_TIME) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the clock forward by ``seconds``."""
        self.now += seconds


def token_settings(**overrides) -> TokenSettings:
    """Return HS256 ``TokenSettings`` (900 s lifetime, no leeway), overridable per test."""
    values = dict(
        algorithm="HS256",
        signing_key=TEST_KEY,
        verifying_key=TEST_KEY,
        issuer="infinity-api",
        audience="infinity-chat",
        ttl_seconds=900,
        leeway_seconds=0,
    )
    values.update(overrides)
    return TokenSettings(**values)


def make_user(
    client_id: str = "bank-a",
    username: str = "sita",
    *,
    user_id: str | None = None,
    all_branches: bool = False,
    branches: tuple[str, ...] = (),
    is_active: bool = True,
    password_hash: str = PASSWORD_HASH,
) -> UserRecord:
    """Build a ``UserRecord`` (default: active branch-less ``sita`` of ``bank-a``)."""
    return UserRecord(
        client_id=client_id,
        user_id=user_id or username,
        username=username,
        full_name=username.title(),
        password_hash=password_hash,
        is_active=is_active,
        all_branches=all_branches,
        branch_codes=branches,
    )


class InMemoryUserDirectory(UserDirectory):
    """``UserDirectory`` backed by dicts keyed by client id and (client id, username)."""

    def __init__(self, clients: list[ClientRecord], users: list[UserRecord]) -> None:
        self._clients = {c.client_id: c for c in clients}
        self._users = {(u.client_id, u.username): u for u in users}

    def find_client(self, client_id: str) -> ClientRecord | None:
        return self._clients.get(client_id)

    def find_user(self, client_id: str, username: str) -> UserRecord | None:
        return self._users.get((client_id, username))

    def ping(self) -> None:
        return None


class InMemoryBranchCatalog(BranchCatalog):
    """``BranchCatalog`` over a fixed set of open branch codes (the same for every client)."""

    def __init__(self, open_branches: tuple[str, ...] = OPEN_BRANCHES) -> None:
        self.open_branches = set(open_branches)

    def is_open_branch(self, client_id: str, branch_code: str) -> bool:
        return branch_code in self.open_branches


class InMemoryThrottle(LoginThrottle):
    """``LoginThrottle`` that reports a lockout once a key reaches ``max_failures``."""

    def __init__(self, max_failures: int = 3, lockout_seconds: int = 600) -> None:
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self.failures: dict[str, int] = {}

    def retry_after(self, key: str) -> int:
        """Return ``lockout_seconds`` when the key is locked, else 0."""
        return self.lockout_seconds if self.failures.get(key, 0) >= self.max_failures else 0

    def record_failure(self, key: str) -> None:
        """Count one failed attempt for ``key``."""
        self.failures[key] = self.failures.get(key, 0) + 1

    def reset(self, key: str) -> None:
        """Forget the failures for ``key``."""
        self.failures.pop(key, None)


def default_directory() -> InMemoryUserDirectory:
    """Two clients that both have a user called 'ram' (different people, different rights)."""
    return InMemoryUserDirectory(
        clients=[
            ClientRecord("bank-a", True),
            ClientRecord("bank-b", True),
            ClientRecord("bank-off", False),
        ],
        users=[
            make_user("bank-a", "sita", all_branches=True),
            make_user("bank-a", "ram", user_id="A-0093", branches=("014", "022")),
            make_user("bank-b", "ram", user_id="B-0093", branches=("501",)),
            make_user("bank-a", "gone", is_active=False, branches=("014",)),
            make_user("bank-a", "norights"),
            make_user("bank-off", "ghost", branches=("001",)),
        ],
    )


def build_auth_service(
    directory: UserDirectory | None = None,
    throttle: LoginThrottle | None = None,
    tokens: TokenService | None = None,
    redis: FakeRedis | None = None,
    clock: FakeClock | None = None,
    branches: BranchCatalog | None = None,
) -> AuthService:
    """Build a real ``AuthService`` and ``RefreshService`` around the given or default fakes."""
    directory = directory or default_directory()
    branches = branches or InMemoryBranchCatalog()
    tokens = tokens or TokenService(token_settings())
    sessions = RefreshService(
        directory=directory,
        branches=branches,
        tokens=tokens,
        store=RedisRefreshTokenStore(redis or FakeRedis(), SESSION_MAX),
        token_ttl_seconds=REFRESH_TTL,
        session_max_seconds=SESSION_MAX,
        clock=clock or FakeClock(),
    )
    return AuthService(
        directory=directory,
        branches=branches,
        hasher=HASHER,
        tokens=tokens,
        throttle=throttle or InMemoryThrottle(),
        sessions=sessions,
    )
