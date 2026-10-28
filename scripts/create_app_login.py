"""Create the least-privilege logins the API uses (data reader, audit writer); stop using ``sa``.

OPERATOR TOOL, run once per database server by someone with administrator rights. It creates the
SQL login and database user ``infinity_app_reader`` and grants it SELECT on exactly the objects
the API reads (the ``vw_*`` views, the ``DIM_*`` dimension tables used by the tools, and
``dbo.conversation_turns`` for chat history), nothing else: no core-banking tables, no write rights,
and an explicit DENY on the ``control`` schema (password hashes). The views read their base tables
through ownership chaining, so no base-table grants are needed. Then it updates ``.env``:
``SQL_USER``/``SQL_PASSWORD`` become the new login, and the previous administrator login is moved to
``SQL_ADMIN_USER``/``SQL_ADMIN_PASSWORD`` (used only by operator scripts) unless those are set.

It also creates ``infinity_audit_writer``, the login that writes the conversation log: INSERT on
``dbo.conversation_turns`` and an explicit DENY of SELECT/UPDATE/DELETE there, so a leaked audit
credential can add rows but never read or change the log. ``SQL_AUDIT_USER``/``SQL_AUDIT_PASSWORD``
in ``.env`` are updated to it.

Run from the project root::

    python -m scripts.create_app_login            # uses SQL_ADMIN_* or prompts for the admin login
    python -m scripts.create_app_login --env-file /path/to/other/.env   # also write another .env

Depends on:
    - ``scripts.admin_db``: administrator connection.
    - ``app.config``: server and database settings.
    - ``sqlalchemy``: executes the statements.

Used by:
    - Entry point; run manually. Documented in ``docs/deployment.md``.
    - ``tests/test_operator_scripts.py`` keeps ``READ_OBJECTS`` in step with the SQL the app runs.

Notes:
    - Idempotent. If ``.env`` already uses ``infinity_app_reader`` its password is kept.
    - The legacy Streamlit demo reads core-banking user tables and will not work with this login;
      it is a development tool and is replaced by the API's own login.
"""

import argparse
import pathlib
import re
import secrets
import sys

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.config import get_settings
from scripts.admin_db import ADMIN_PASSWORD_ENV, ADMIN_USER_ENV, admin_engine

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP_LOGIN = "infinity_app_reader"
AUDIT_LOGIN = "infinity_audit_writer"
AUDIT_TABLE = "dbo.conversation_turns"
PASSWORD_BYTES = 18
READ_OBJECTS = (
    "dbo.vw_MetricSnapshot",
    "dbo.vw_BalanceTrend",
    "dbo.vw_RatioSnapshot",
    "dbo.vw_Anomalies",
    "dbo.vw_CAGR",
    "dbo.DIM_ACCOUNT_HEAD",
    "dbo.DIM_DATE",
    "dbo.DIM_BRANCH",
    "dbo.conversation_turns",
)


def ensure_login(connection: Connection, password: str | None, login: str = APP_LOGIN) -> None:
    """Creates the login (or resets its password when ``password`` is given) and database user."""
    exists = connection.execute(
        text("SELECT COUNT(*) FROM sys.server_principals WHERE name = :n"), {"n": login}
    ).scalar()
    if password is not None:
        verb = "ALTER" if exists else "CREATE"
        extra = "" if exists else ", CHECK_POLICY = ON"
        connection.exec_driver_sql(f"{verb} LOGIN [{login}] WITH PASSWORD = '{password}'{extra}")
    if not connection.execute(
        text("SELECT COUNT(*) FROM sys.database_principals WHERE name = :n"), {"n": login}
    ).scalar():
        connection.exec_driver_sql(f"CREATE USER [{login}] FOR LOGIN [{login}]")


def grant_audit_access(connection: Connection) -> bool:
    """INSERT-only on the conversation log; False if the table does not exist (nothing granted)."""
    if connection.execute(text("SELECT OBJECT_ID(:o)"), {"o": AUDIT_TABLE}).scalar() is None:
        return False
    connection.exec_driver_sql(f"GRANT INSERT ON {AUDIT_TABLE} TO [{AUDIT_LOGIN}]")
    connection.exec_driver_sql(f"DENY SELECT, UPDATE, DELETE ON {AUDIT_TABLE} TO [{AUDIT_LOGIN}]")
    if connection.execute(text("SELECT SCHEMA_ID('control')")).scalar() is not None:
        connection.exec_driver_sql(f"DENY SELECT ON SCHEMA::control TO [{AUDIT_LOGIN}]")
    return True


def grant_read_access(connection: Connection) -> list[str]:
    """Grants SELECT on each read object; returns the objects that do not exist (skipped)."""
    missing = []
    for obj in READ_OBJECTS:
        if connection.execute(text("SELECT OBJECT_ID(:o)"), {"o": obj}).scalar() is None:
            missing.append(obj)
            continue
        connection.exec_driver_sql(f"GRANT SELECT ON {obj} TO [{APP_LOGIN}]")
    if connection.execute(text("SELECT SCHEMA_ID('control')")).scalar() is not None:
        connection.exec_driver_sql(f"DENY SELECT ON SCHEMA::control TO [{APP_LOGIN}]")
    return missing


def read_env_value(content: str, key: str) -> str:
    """Value of ``KEY=`` in the file text, or an empty string."""
    match = re.search(rf"^{key}=([^\r\n]*)", content, re.MULTILINE)
    return match.group(1).strip() if match else ""


def set_env_values(path: pathlib.Path, values: dict[str, str]) -> None:
    """Sets ``KEY=value`` lines in an env file in place, keeping its line endings."""
    content = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in content else "\n"
    for key, value in values.items():
        pattern = re.compile(rf"^{key}=[^\r\n]*", re.MULTILINE)
        if pattern.search(content):
            content = pattern.sub(lambda _m, k=key, v=value: f"{k}={v}", content, count=1)
        else:
            content += ("" if content.endswith(newline) else newline) + f"{key}={value}{newline}"
    path.write_bytes(content.encode("utf-8"))


def new_password(prefix: str) -> str:
    """A generated password that satisfies SQL Server's complexity rules and the .env format."""
    return f"{prefix}-{secrets.token_urlsafe(PASSWORD_BYTES)}!7"


def main() -> int:
    """Create both logins, grant access, update the env file(s); returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", type=pathlib.Path, action="append", default=[])
    args = parser.parse_args()
    env_files = [ROOT / ".env", *args.env_file]

    settings = get_settings()
    app_password = None if (settings.SQL_USER or "").lower() == APP_LOGIN else new_password("Ap")
    audit_password = (
        None if (settings.SQL_AUDIT_USER or "").lower() == AUDIT_LOGIN else new_password("Au")
    )

    engine = admin_engine()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        ensure_login(connection, app_password, APP_LOGIN)
        missing = grant_read_access(connection)
        ensure_login(connection, audit_password, AUDIT_LOGIN)
        audit_granted = grant_audit_access(connection)
    print(f"login {APP_LOGIN}: {'kept as it was' if app_password is None else 'password set'}")
    print(f"granted SELECT on {len(READ_OBJECTS) - len(missing)} objects; no other rights")
    if missing:
        print("not found, skipped:", ", ".join(missing))
    print(f"login {AUDIT_LOGIN}: {'kept as it was' if audit_password is None else 'password set'}")
    print(
        f"audit rights: {'INSERT only on ' + AUDIT_TABLE if audit_granted else 'table not found'}"
    )

    if app_password is None and audit_password is None:
        print("env files left as they were")
        return 0
    for path in env_files:
        content = path.read_bytes().decode("utf-8")
        values: dict[str, str] = {}
        if app_password is not None:
            values.update({"SQL_USER": APP_LOGIN, "SQL_PASSWORD": app_password})
            if not read_env_value(content, ADMIN_USER_ENV) and read_env_value(content, "SQL_USER"):
                values[ADMIN_USER_ENV] = read_env_value(content, "SQL_USER")
                values[ADMIN_PASSWORD_ENV] = read_env_value(content, "SQL_PASSWORD")
        if audit_password is not None:
            values.update({"SQL_AUDIT_USER": AUDIT_LOGIN, "SQL_AUDIT_PASSWORD": audit_password})
        set_env_values(path, values)
        print(f"updated {path.name}: {', '.join(sorted(values))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
