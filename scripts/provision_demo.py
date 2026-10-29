"""Provision the demo control database and seed demo users that mirror the Streamlit demo users.

DEVELOPMENT ONLY. This is an operator tool that WRITES to the SQL Server named in ``.env``; it
refuses to run unless ``APP_ENV=development``. It is idempotent: running it twice changes nothing
the second time (existing users and passwords are never overwritten).

Steps, in order:
    1. Apply ``database/control/001_control_schema.sql`` (schema ``control`` and its three tables)
       and ``database/migration/4_conversation_log_client.sql`` (``client_id`` on
       ``dbo.conversation_turns``). Both files are themselves idempotent.
    2. Create the least-privilege login ``infinity_control_reader`` (SELECT on schema ``control``
       only) with a generated password.
    3. Seed client ``demo`` and one user per active user of the legacy demo (the 46 users the
       Streamlit picker lists): ``username`` is the legacy user id, branch rights are copied, and a
       user who holds EVERY active branch gets ``all_branches = 1``. All demo users share one generated demo password, stored only
       as per-user scrypt hashes.
    4. Fill the empty auth settings in ``.env`` and write the demo credentials to
       ``docs/demo_accounts.local.md`` (git-ignored).

Run from the project root::

    python -m scripts.provision_demo

Depends on:
    - ``app.auth.password``: ``ScryptPasswordHasher`` hashes the demo password.
    - ``app.config``: connection settings and ``APP_ENV``.
    - ``app.services.user_service``: ``UserService`` reads the legacy users and branches,
      through the administrator engine (the app's reader login has no rights on those tables).
    - ``scripts.admin_db``: administrator connection (``SQL_ADMIN_USER``/``SQL_ADMIN_PASSWORD``).
    - ``sqlalchemy``: executes the SQL files and statements.

Used by:
    - Entry point; run manually. Documented in ``docs/auth_and_tenancy.md`` and ``docs/demo.md``.

Notes:
    - Uses the administrator login from ``scripts.admin_db``, which needs rights to create schemas,
      tables and logins. It never prints passwords; the generated ones go only to ``.env`` and the local
      credentials file.
"""

import pathlib
import re
import secrets
import string
import sys
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from app.auth.password import ScryptPasswordHasher
from app.config import get_settings
from app.services.user_service import UserService
from scripts.admin_db import admin_engine

ROOT = pathlib.Path(__file__).resolve().parents[1]
SQL_FILES = (
    ROOT / "database" / "control" / "001_control_schema.sql",
    ROOT / "database" / "migration" / "4_conversation_log_client.sql",
)
ENV_FILE = ROOT / ".env"
ACCOUNTS_FILE = ROOT / "docs" / "demo_accounts.local.md"

DEMO_CLIENT_ID = "demo"
DEMO_CLIENT_NAME = "Demo Co-operative"
READER_LOGIN = "infinity_control_reader"
READER_PASSWORD_BYTES = 18
DEMO_PASSWORD_LENGTH = 10
PASSWORD_ALPHABET = "".join(c for c in string.ascii_letters + string.digits if c not in "0OlI1")
_GO_LINE = re.compile(r"^\s*GO\s*$", re.IGNORECASE | re.MULTILINE)


def apply_sql_file(connection: Connection, path: pathlib.Path) -> int:
    """Runs a T-SQL file batch by batch (split on ``GO`` lines); returns the batch count."""
    batches = [b.strip() for b in _GO_LINE.split(path.read_text(encoding="utf-8")) if b.strip()]
    for batch in batches:
        connection.exec_driver_sql(batch)
    return len(batches)


def random_password(length: int) -> str:
    """Readable random password without look-alike characters."""
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


def ensure_reader_login(connection: Connection, database: str, password: str | None) -> bool:
    """Creates the read-only login/user (SELECT on schema ``control``). True if a password was set.

    ``password`` is None when the login already exists and keeps its current password.
    """
    exists = connection.execute(
        text("SELECT COUNT(*) FROM sys.server_principals WHERE name = :name"),
        {"name": READER_LOGIN},
    ).scalar()
    if password is not None:
        verb = "ALTER" if exists else "CREATE"
        connection.exec_driver_sql(
            f"{verb} LOGIN [{READER_LOGIN}] WITH PASSWORD = '{password}'"
            + (", CHECK_POLICY = ON" if not exists else "")
        )
    if not connection.execute(
        text("SELECT COUNT(*) FROM sys.database_principals WHERE name = :name"),
        {"name": READER_LOGIN},
    ).scalar():
        connection.exec_driver_sql(f"CREATE USER [{READER_LOGIN}] FOR LOGIN [{READER_LOGIN}]")
    connection.exec_driver_sql(f"GRANT SELECT ON SCHEMA::control TO [{READER_LOGIN}]")
    return password is not None


def legacy_user_service(engine: Engine) -> UserService:
    """Reads the legacy users through the administrator engine.

    The app's own login is least-privilege and cannot read the legacy user tables.
    """
    return UserService(db=SimpleNamespace(engine=engine))


def seed(
    connection: Connection, demo_password: str, service: UserService
) -> tuple[int, int, list[dict]]:
    """Seeds client ``demo`` and the legacy demo users; returns (new, existing, summary rows)."""
    all_codes = {b["branch_code"] for b in service.list_branches()}
    hasher = ScryptPasswordHasher()
    connection.execute(
        text(
            "IF NOT EXISTS (SELECT 1 FROM control.client WHERE client_id = :client_id) "
            "INSERT INTO control.client (client_id, display_name) VALUES (:client_id, :name)"
        ),
        {"client_id": DEMO_CLIENT_ID, "name": DEMO_CLIENT_NAME},
    )
    created = existing = 0
    summary: list[dict] = []
    for user in service.list_users():
        user_id, full_name = user["user_id"], user["full_name"]
        branches = sorted(set(user["branches"]))
        is_head_office = set(branches) == all_codes
        params = {"client_id": DEMO_CLIENT_ID, "user_id": user_id}
        if connection.execute(
            text(
                "SELECT COUNT(*) FROM control.app_user "
                "WHERE client_id = :client_id AND user_id = :user_id"
            ),
            params,
        ).scalar():
            existing += 1
        else:
            connection.execute(
                text(
                    "INSERT INTO control.app_user (client_id, user_id, username, full_name, "
                    "password_hash, all_branches) VALUES (:client_id, :user_id, :user_id, :full_name, "
                    ":password_hash, :all_branches)"
                ),
                {
                    **params,
                    "full_name": full_name,
                    "password_hash": hasher.hash(demo_password),
                    "all_branches": 1 if is_head_office else 0,
                },
            )
            created += 1
        for code in branches:
            connection.execute(
                text(
                    "IF NOT EXISTS (SELECT 1 FROM control.user_branch_right WHERE client_id = "
                    ":client_id AND user_id = :user_id AND branch_code = :code) INSERT INTO "
                    "control.user_branch_right (client_id, user_id, branch_code) "
                    "VALUES (:client_id, :user_id, :code)"
                ),
                {**params, "code": code},
            )
        summary.append(
            {"user_id": user_id, "name": full_name, "branches": branches, "head": is_head_office}
        )
    return created, existing, summary


def update_env(values: dict[str, str]) -> None:
    """Sets ``KEY=value`` lines in ``.env`` in place (keeps the file's line endings)."""
    content = ENV_FILE.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in content else "\n"
    for key, value in values.items():
        pattern = re.compile(rf"^{key}=[^\r\n]*", re.MULTILINE)
        if pattern.search(content):
            content = pattern.sub(lambda _m, k=key, v=value: f"{k}={v}", content, count=1)
        else:
            content += ("" if content.endswith(newline) else newline) + f"{key}={value}{newline}"
    ENV_FILE.write_bytes(content.encode("utf-8"))


def write_accounts_file(demo_password: str, summary: list[dict]) -> None:
    """Writes the demo logins (git-ignored) for whoever runs the demo."""
    lines = [
        "# Demo accounts (local file, never commit)",
        "",
        f"- Client id: `{DEMO_CLIENT_ID}`",
        f"- Password for every demo user: `{demo_password}`",
        "- Username: the legacy user id shown below.",
        "- `ALL` = head-office style user (every branch); otherwise the listed branches only.",
        "",
        "| Username | Name | Scope |",
        "|---|---|---|",
    ]
    for row in sorted(summary, key=lambda r: (not r["head"], r["user_id"])):
        scope = "ALL" if row["head"] else ", ".join(row["branches"])
        lines.append(f"| {row['user_id']} | {row['name']} | {scope} |")
    ACCOUNTS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    """Runs the four provisioning steps; returns the process exit code."""
    settings = get_settings()
    if settings.APP_ENV.lower() != "development":
        print("Refusing to run: APP_ENV is not 'development'.", file=sys.stderr)
        return 1
    print(f"Target: {settings.SQL_SERVER} / {settings.SQL_DB} (development)")

    engine = admin_engine()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        for path in SQL_FILES:
            print(f"applied {path.name}: {apply_sql_file(connection, path)} batches")

        reader_password = (
            None
            if settings.CONTROL_SQL_PASSWORD
            else f"Ic-{secrets.token_urlsafe(READER_PASSWORD_BYTES)}!7"
        )
        if ensure_reader_login(connection, settings.SQL_DB, reader_password):
            print(f"reader login {READER_LOGIN}: password set")
        else:
            print(f"reader login {READER_LOGIN}: kept as it was")

    demo_password = random_password(DEMO_PASSWORD_LENGTH)
    with engine.begin() as connection:
        created, existing, summary = seed(connection, demo_password, legacy_user_service(engine))
    print(f"users: {created} created, {existing} already existed ({len(summary)} total)")

    env_values = {
        "CONTROL_SQL_DB": settings.SQL_DB,
        "CONTROL_SQL_USER": READER_LOGIN,
        "DATA_SOURCE_CLIENT_IDS": DEMO_CLIENT_ID,
    }
    if reader_password:
        env_values["CONTROL_SQL_PASSWORD"] = reader_password
    update_env(env_values)
    print("updated .env (CONTROL_SQL_*, DATA_SOURCE_CLIENT_IDS)")

    if created:
        write_accounts_file(demo_password, summary)
        print(f"demo credentials written to {ACCOUNTS_FILE.relative_to(ROOT)}")
    else:
        print("no new users: existing passwords and the credentials file were left untouched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
