"""Manage clients, users, passwords and branch rights in the control database (operator CLI).

OPERATOR TOOL. The API only READS the control database (its login has SELECT and nothing else), so
user and client administration happens here, with the administrator login from ``scripts.admin_db``.
Self-registration does not exist by design: in a banking system the bank decides who may use the
service, and an operator (or an onboarding job calling these same functions) records it. Typical
tasks::

    python -m scripts.manage_control_db list-clients
    python -m scripts.manage_control_db list-users --client demo
    python -m scripts.manage_control_db add-client himal-bank "Himal Bank"
    python -m scripts.manage_control_db add-user --client himal-bank --user-id 0201 \\
        --username sita.sharma --full-name "Sita Sharma" --role BRANCH_MANAGER --branches 014,022
    python -m scripts.manage_control_db add-user --client himal-bank --user-id 0001 \\
        --username head.office --full-name "Head Office" --role HEAD_OFFICE --all-branches
    python -m scripts.manage_control_db set-password --client himal-bank --username sita.sharma
    python -m scripts.manage_control_db set-user-active --client himal-bank --username sita.sharma --inactive
    python -m scripts.manage_control_db grant-branch --client himal-bank --username sita.sharma 031
    python -m scripts.manage_control_db revoke-branch --client himal-bank --username sita.sharma 022

Passwords are typed at a hidden prompt (at least ``MIN_PASSWORD_LENGTH`` characters) and stored only
as salted scrypt hashes. Changes take effect for logins immediately and for existing sessions at
their next token renewal (at most one access-token lifetime), because renewal re-reads the user.
Every statement uses bound parameters.

Depends on:
    - ``app.auth.password``: ``ScryptPasswordHasher`` (the same hashing the login service verifies).
    - ``scripts.admin_db``: administrator connection.
    - ``sqlalchemy``: statements against the ``control`` schema.

Used by:
    - Entry point; run manually. Documented in ``docs/deployment.md``.
    - ``tests/test_operator_scripts.py`` exercises every operation on SQLite.

Notes:
    - ``set-password`` also works for a locked-out user; the lockout itself expires on its own.
    - Deactivating a client or a user blocks new logins and token renewals.
"""

import argparse
import getpass
import re
import sys
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.auth.password import ScryptPasswordHasher
from scripts.admin_db import admin_engine

MIN_PASSWORD_LENGTH = 10
ROLE_BRANCH_MANAGER = "BRANCH_MANAGER"
_CLIENT_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_BRANCH = re.compile(r"^[A-Za-z0-9]{1,10}$")
_USER_FIELD = re.compile(r"^[^\s;'\"]{1,100}$")


class ManageError(Exception):
    """An operator mistake (unknown client or user, malformed value); the message is safe to print."""


def _require(pattern: re.Pattern[str], value: str, what: str) -> str:
    if not pattern.match(value or ""):
        raise ManageError(f"Invalid {what}: {value!r}")
    return value


def _require_one_row(count: int, what: str) -> None:
    if count != 1:
        raise ManageError(f"{what} not found")


def add_client(connection: Connection, client_id: str, display_name: str) -> bool:
    """Creates the client; returns False if it already exists."""
    _require(_CLIENT_ID, client_id, "client id")
    if not display_name.strip():
        raise ManageError("A display name is required")
    result = connection.execute(
        text(
            "INSERT INTO control.client (client_id, display_name) SELECT :id, :name "
            "WHERE NOT EXISTS (SELECT 1 FROM control.client WHERE client_id = :id)"
        ),
        {"id": client_id, "name": display_name.strip()},
    )
    return result.rowcount == 1


def add_user(
    connection: Connection,
    *,
    client_id: str,
    user_id: str,
    username: str,
    full_name: str,
    password: str,
    role: str = ROLE_BRANCH_MANAGER,
    all_branches: bool = False,
    branches: Sequence[str] = (),
) -> None:
    """Creates a user of an existing client with a hashed password and branch rights."""
    _require(_CLIENT_ID, client_id, "client id")
    for value, label in ((user_id, "user id"), (username, "username"), (role, "role")):
        _require(_USER_FIELD, value, label)
    if not full_name.strip():
        raise ManageError("A full name is required")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ManageError(f"The password must have at least {MIN_PASSWORD_LENGTH} characters")
    branches = [_require(_BRANCH, b, "branch code") for b in branches]
    if not all_branches and not branches:
        raise ManageError("Give --branches, or --all-branches for a head-office style user")
    if not connection.execute(
        text("SELECT COUNT(*) FROM control.client WHERE client_id = :c"), {"c": client_id}
    ).scalar():
        raise ManageError(f"Client {client_id!r} does not exist; add it first")
    if connection.execute(
        text(
            "SELECT COUNT(*) FROM control.app_user WHERE client_id = :c "
            "AND (user_id = :u OR username = :n)"
        ),
        {"c": client_id, "u": user_id, "n": username},
    ).scalar():
        raise ManageError("That user id or username already exists for this client")
    connection.execute(
        text(
            "INSERT INTO control.app_user (client_id, user_id, username, full_name, role, "
            "password_hash, all_branches) VALUES (:c, :u, :n, :full, :role, :hash, :all)"
        ),
        {
            "c": client_id,
            "u": user_id,
            "n": username,
            "full": full_name.strip(),
            "role": role,
            "hash": ScryptPasswordHasher().hash(password),
            "all": 1 if all_branches else 0,
        },
    )
    for code in branches:
        grant_branch(connection, client_id, username, code)


def set_password(connection: Connection, client_id: str, username: str, password: str) -> None:
    """Replaces a user's password hash."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ManageError(f"The password must have at least {MIN_PASSWORD_LENGTH} characters")
    result = connection.execute(
        text(
            "UPDATE control.app_user SET password_hash = :hash "
            "WHERE client_id = :c AND username = :n"
        ),
        {"hash": ScryptPasswordHasher().hash(password), "c": client_id, "n": username},
    )
    _require_one_row(result.rowcount, "User")


def set_user_active(connection: Connection, client_id: str, username: str, active: bool) -> None:
    """Activates or deactivates a user (a deactivated user cannot log in or renew a session)."""
    result = connection.execute(
        text("UPDATE control.app_user SET is_active = :a WHERE client_id = :c AND username = :n"),
        {"a": 1 if active else 0, "c": client_id, "n": username},
    )
    _require_one_row(result.rowcount, "User")


def set_client_active(connection: Connection, client_id: str, active: bool) -> None:
    """Activates or deactivates a whole client."""
    result = connection.execute(
        text("UPDATE control.client SET is_active = :a WHERE client_id = :c"),
        {"a": 1 if active else 0, "c": client_id},
    )
    _require_one_row(result.rowcount, "Client")


def set_all_branches(connection: Connection, client_id: str, username: str, on: bool) -> None:
    """Turns the 'every branch' (head office) right on or off for a user."""
    result = connection.execute(
        text(
            "UPDATE control.app_user SET all_branches = :a WHERE client_id = :c AND username = :n"
        ),
        {"a": 1 if on else 0, "c": client_id, "n": username},
    )
    _require_one_row(result.rowcount, "User")


def _user_id_of(connection: Connection, client_id: str, username: str) -> str:
    user_id = connection.execute(
        text("SELECT user_id FROM control.app_user WHERE client_id = :c AND username = :n"),
        {"c": client_id, "n": username},
    ).scalar()
    if user_id is None:
        raise ManageError("User not found")
    return str(user_id)


def grant_branch(connection: Connection, client_id: str, username: str, branch: str) -> None:
    """Gives a user the right to one branch (no effect if they already have it)."""
    _require(_BRANCH, branch, "branch code")
    user_id = _user_id_of(connection, client_id, username)
    connection.execute(
        text(
            "INSERT INTO control.user_branch_right (client_id, user_id, branch_code) "
            "SELECT :c, :u, :b WHERE NOT EXISTS (SELECT 1 FROM control.user_branch_right "
            "WHERE client_id = :c AND user_id = :u AND branch_code = :b)"
        ),
        {"c": client_id, "u": user_id, "b": branch},
    )


def revoke_branch(connection: Connection, client_id: str, username: str, branch: str) -> None:
    """Removes a user's right to one branch."""
    user_id = _user_id_of(connection, client_id, username)
    connection.execute(
        text(
            "DELETE FROM control.user_branch_right "
            "WHERE client_id = :c AND user_id = :u AND branch_code = :b"
        ),
        {"c": client_id, "u": user_id, "b": branch},
    )


def list_clients(connection: Connection) -> list[tuple]:
    """Every client with its status and user count."""
    rows = connection.execute(
        text(
            "SELECT c.client_id, c.display_name, c.is_active, "
            "(SELECT COUNT(*) FROM control.app_user u WHERE u.client_id = c.client_id) "
            "FROM control.client c ORDER BY c.client_id"
        )
    )
    return [tuple(r) for r in rows]


def list_users(connection: Connection, client_id: str) -> list[tuple]:
    """Users of a client: username, user id, name, role, status, scope and branch list."""
    users = connection.execute(
        text(
            "SELECT username, user_id, full_name, role, is_active, all_branches "
            "FROM control.app_user WHERE client_id = :c ORDER BY username"
        ),
        {"c": client_id},
    ).fetchall()
    result = []
    for username, user_id, full_name, role, is_active, all_branches in users:
        codes = connection.execute(
            text(
                "SELECT branch_code FROM control.user_branch_right "
                "WHERE client_id = :c AND user_id = :u ORDER BY branch_code"
            ),
            {"c": client_id, "u": user_id},
        ).scalars()
        scope = "ALL" if all_branches else ",".join(codes) or "(none)"
        result.append(
            (username, user_id, full_name, role, "active" if is_active else "INACTIVE", scope)
        )
    return result


def _ask_new_password() -> str:
    first = getpass.getpass("New password: ")
    if getpass.getpass("Repeat password: ") != first:
        raise ManageError("The passwords do not match")
    return first


def build_parser() -> argparse.ArgumentParser:
    """The command-line grammar."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("list-clients")
    p = commands.add_parser("list-users")
    p.add_argument("--client", required=True)

    p = commands.add_parser("add-client")
    p.add_argument("client_id")
    p.add_argument("display_name")

    p = commands.add_parser("add-user")
    for name in ("--client", "--user-id", "--username", "--full-name"):
        p.add_argument(name, required=True)
    p.add_argument("--role", default=ROLE_BRANCH_MANAGER)
    scope = p.add_mutually_exclusive_group(required=True)
    scope.add_argument("--all-branches", action="store_true")
    scope.add_argument("--branches", help="comma separated branch codes")

    for name in (
        "set-password",
        "set-user-active",
        "set-all-branches",
        "grant-branch",
        "revoke-branch",
    ):
        p = commands.add_parser(name)
        p.add_argument("--client", required=True)
        p.add_argument("--username", required=True)
        if name in ("grant-branch", "revoke-branch"):
            p.add_argument("branch")
        if name == "set-user-active":
            state = p.add_mutually_exclusive_group(required=True)
            state.add_argument("--active", action="store_true")
            state.add_argument("--inactive", action="store_true")
        if name == "set-all-branches":
            state = p.add_mutually_exclusive_group(required=True)
            state.add_argument("--on", action="store_true")
            state.add_argument("--off", action="store_true")

    p = commands.add_parser("set-client-active")
    p.add_argument("--client", required=True)
    state = p.add_mutually_exclusive_group(required=True)
    state.add_argument("--active", action="store_true")
    state.add_argument("--inactive", action="store_true")
    return parser


def run(connection: Connection, args: argparse.Namespace) -> str:
    """Executes one parsed command and returns the message to print."""
    command = args.command
    if command == "list-clients":
        return "\n".join(" | ".join(map(str, row)) for row in list_clients(connection)) or "(none)"
    if command == "list-users":
        rows = list_users(connection, args.client)
        return "\n".join(" | ".join(map(str, row)) for row in rows) or "(no users)"
    if command == "add-client":
        created = add_client(connection, args.client_id, args.display_name)
        return "client created" if created else "client already exists (unchanged)"
    if command == "add-user":
        branches = [b.strip() for b in (args.branches or "").split(",") if b.strip()]
        add_user(
            connection,
            client_id=args.client,
            user_id=args.user_id,
            username=args.username,
            full_name=args.full_name,
            password=_ask_new_password(),
            role=args.role,
            all_branches=args.all_branches,
            branches=branches,
        )
        return "user created"
    if command == "set-password":
        set_password(connection, args.client, args.username, _ask_new_password())
        return "password changed"
    if command == "set-user-active":
        set_user_active(connection, args.client, args.username, args.active)
        return "user activated" if args.active else "user deactivated"
    if command == "set-client-active":
        set_client_active(connection, args.client, args.active)
        return "client activated" if args.active else "client deactivated"
    if command == "set-all-branches":
        set_all_branches(connection, args.client, args.username, args.on)
        return "all-branches right " + ("on" if args.on else "off")
    if command == "grant-branch":
        grant_branch(connection, args.client, args.username, args.branch)
        return "branch granted"
    revoke_branch(connection, args.client, args.username, args.branch)
    return "branch revoked"


def main() -> int:
    """Parse the command line, run it in one transaction, print the outcome."""
    args = build_parser().parse_args()
    try:
        with admin_engine().begin() as connection:
            print(run(connection, args))
    except ManageError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
