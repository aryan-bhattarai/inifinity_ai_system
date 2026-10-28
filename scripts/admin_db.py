"""Administrator database connection shared by the operator scripts (never used by the API).

Operator layer. The running API connects with least-privilege logins only (a data reader, a
control reader, an audit writer). The scripts that create schemas, logins and users need more, so
they use a separate administrator login that is NOT the application's ``SQL_USER``. Its credentials
come from the ``SQL_ADMIN_USER`` and ``SQL_ADMIN_PASSWORD`` environment variables (a developer's
local ``.env`` may hold them; the server's must not) or, if they are absent and a terminal is
attached, from a hidden prompt. The target server and database are the ones in the normal
settings (``SQL_SERVER``, ``SQL_DB``).

Depends on:
    - ``app.config``: server, database and ODBC driver settings (also loads ``.env``).
    - ``app.services.database_service``: ``build_connection_url``.
    - ``sqlalchemy``: engine creation.

Used by:
    - ``scripts.provision_demo``, ``scripts.create_app_login``, ``scripts.manage_control_db``.
    - ``tests/test_operator_scripts.py``.

Notes:
    - Passwords are never printed or logged.
"""

import getpass
import os
import sys

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.config import get_settings
from app.services.database_service import build_connection_url

ADMIN_USER_ENV = "SQL_ADMIN_USER"
ADMIN_PASSWORD_ENV = "SQL_ADMIN_PASSWORD"


def admin_credentials() -> tuple[str, str]:
    """Administrator login and password from the environment, or from a hidden prompt."""
    user = os.environ.get(ADMIN_USER_ENV, "")
    password = os.environ.get(ADMIN_PASSWORD_ENV, "")
    if user and password:
        return user, password
    if not sys.stdin.isatty():
        sys.exit(
            f"No administrator login: set {ADMIN_USER_ENV} and {ADMIN_PASSWORD_ENV} "
            "or run this from a terminal."
        )
    user = user or input("SQL administrator login: ").strip()
    return user, getpass.getpass(f"Password for {user}: ")


def admin_engine() -> Engine:
    """Engine for the configured server/database using the administrator login."""
    settings = get_settings()
    user, password = admin_credentials()
    url = build_connection_url(
        settings.SQL_SERVER, settings.SQL_DB, settings.SQL_DRIVER, f"UID={user};PWD={password}"
    )
    return create_engine(url)
