"""Branch scope rules for a session.

Layer: auth. ``resolve_scope`` decides which branches a session covers. A branch requested at
login can only narrow the user's rights: it must match the branch pattern, unless the user
has all-branch rights be in the user's rights list, and be an open branch in the
``BranchCatalog``; otherwise ``BranchNotPermittedError``.
Without a request, an all-branch user gets scope ``ALL`` and a branch user gets their sorted
branch list. Users with no rights are refused (fail closed), and a list longer than
``MAX_BRANCHES_IN_TOKEN`` raises ``TooManyBranchesError`` because it must fit in a token.
``build_principal`` wraps this into a ``Principal`` bound to one login session. It is re-applied
on every refresh so removed rights and closed branches take effect.

Depends on:
    - ``app.auth.branch_catalog``: ``BranchCatalog`` (does the requested branch exist).
    - ``app.auth.directory``: ``UserRecord`` input.
    - ``app.auth.errors``: branch errors.
    - ``app.auth.models``: ``AccessScope`` and ``Principal`` outputs.

Used by:
    - ``app.auth.login_service``: at login.
    - ``app.auth.refresh_service``: at every renewal.
    - ``tests.test_auth_login``: uses ``MAX_BRANCHES_IN_TOKEN``.
"""

import re

from app.auth.branch_catalog import BranchCatalog
from app.auth.directory import UserRecord
from app.auth.errors import BranchNotPermittedError, TooManyBranchesError
from app.auth.models import AccessScope, Principal

MAX_BRANCHES_IN_TOKEN = 100
_BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9]{1,10}$")


def resolve_scope(
    user: UserRecord, branch_id: str | None, branches: BranchCatalog
) -> tuple[AccessScope, tuple[str, ...]]:
    """Decides which branches a session covers. A requested branch can only narrow it."""
    if branch_id is not None:
        if not _BRANCH_PATTERN.match(branch_id):
            raise BranchNotPermittedError("Invalid branch code")
        if not user.all_branches and branch_id not in user.branch_codes:
            raise BranchNotPermittedError("Branch is not within your rights")
        if not branches.is_open_branch(user.client_id, branch_id):
            raise BranchNotPermittedError("Branch does not exist or is closed")
        return AccessScope.BRANCHES, (branch_id,)
    if user.all_branches:
        return AccessScope.ALL, ()
    if not user.branch_codes:
        raise BranchNotPermittedError("User has no branch rights")
    if len(user.branch_codes) > MAX_BRANCHES_IN_TOKEN:
        raise TooManyBranchesError("Too many branches; log in with a specific branch")
    return AccessScope.BRANCHES, tuple(sorted(user.branch_codes))


def build_principal(
    user: UserRecord, branch_id: str | None, branches: BranchCatalog, session_id: str
) -> Principal:
    """The identity a token will carry for this user, optional requested branch and session."""
    scope, codes = resolve_scope(user, branch_id, branches)
    return Principal(
        client_id=user.client_id,
        user_id=user.user_id,
        full_name=user.full_name,
        scope=scope,
        branches=codes,
        session_id=session_id,
    )
