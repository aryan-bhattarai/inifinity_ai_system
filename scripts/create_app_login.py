"""Create the least-privilege login the API uses to read data, and stop using ``sa`` at runtime.

OPERATOR TOOL, run once per database server by someone with administrator rights. It creates the
SQL login and database user ``infinity_app_reader`` and grants it SELECT on exactly the objects
the API reads (the ``vw_*`` views, the ``DIM_*`` dimension tables used by the tools, and
``dbo.conversation_turns`` for chat history), nothing else: no core-banking tables, no write rights,
and an explicit DENY on the ``control`` schema (password hashes). The views read their base tables
through ownership chaining, so no base-table grants are needed. Then it updates ``.env``:
``SQL_USER``/``SQL_PASSWORD`` become the new login, and the previous administrator login is moved to
``SQL_ADMIN_USER``/``SQL_ADMIN_PASSWORD`` (used only by operator scripts) unless those are set.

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


def ensure_login(connection: Connection, password: str | None) -> None:
    """Creates the login (or resets its password when ``password`` is given) and database user."""
    exists = connection.execute(
        text("SELECT COUNT(*) FROM sys.server_principals WHERE name = :n"), {"n": APP_LOGIN}
    ).scalar()
    if password is not None:
        verb = "ALTER" if exists else "CREATE"
        extra = "" if exists else ", CHECK_POLICY = ON"
        connection.exec_driver_sql(
            f"{verb} LOGIN [{APP_LOGIN}] WITH PASSWORD = '{password}'{extra}"
        )
    if not connection.execute(
        text("SELECT COUNT(*) FROM sys.database_principals WHERE name = :n"), {"n": APP_LOGIN}
    ).scalar():
        connection.exec_driver_sql(f"CREATE USER [{APP_LOGIN}] FOR LOGIN [{APP_LOGIN}]")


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


def main() -> int:
    """Create the login, grant access, update the env file(s); returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", type=pathlib.Path, action="append", default=[])
    args = parser.parse_args()
    env_files = [ROOT / ".env", *args.env_file]

    settings = get_settings()
    already_app_login = (settings.SQL_USER or "").lower() == APP_LOGIN
    password = None if already_app_login else f"Ap-{secrets.token_urlsafe(PASSWORD_BYTES)}!7"

    engine = admin_engine()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        ensure_login(connection, password)
        missing = grant_read_access(connection)
    print(f"login {APP_LOGIN}: {'kept as it was' if password is None else 'password set'}")
    print(f"granted SELECT on {len(READ_OBJECTS) - len(missing)} objects; no other rights")
    if missing:
        print("not found, skipped:", ", ".join(missing))

    if password is None:
        print("env files left as they were")
        return 0
    for path in env_files:
        content = path.read_bytes().decode("utf-8")
        values = {"SQL_USER": APP_LOGIN, "SQL_PASSWORD": password}
        if not read_env_value(content, ADMIN_USER_ENV) and read_env_value(content, "SQL_USER"):
            values[ADMIN_USER_ENV] = read_env_value(content, "SQL_USER")
            values[ADMIN_PASSWORD_ENV] = read_env_value(content, "SQL_PASSWORD")
        set_env_values(path, values)
        print(f"updated {path.name}: SQL_USER is now {APP_LOGIN}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
