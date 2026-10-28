"""Tests for how the control-database engine is configured.

Covers ``create_control_engine``: it returns None (so login answers 503) until the control
database name, login and password are all set; the server defaults to ``SQL_SERVER`` when
``CONTROL_SQL_SERVER`` is empty and an explicit server wins; and it never falls back to the
data login's credentials.

Production module under test: ``app.auth.factory``.

Depends on:
    - ``app.config``: ``Settings`` built without a ``.env`` file.
    - ``unittest.mock``: observes the connection URL without connecting.

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest
import urllib.parse
from unittest.mock import patch

from app.auth import factory
from app.config import Settings


def make_settings(**overrides) -> Settings:
    """Settings from defaults plus overrides, ignoring the developer's ``.env`` file."""
    # Explicit blanks for the control settings: app.config loads the real .env into the process
    # environment, and the developer's own control values must not leak into these tests.
    base = dict(
        LANGCHAIN_PROJECT="t",
        SQL_SERVER="10.0.0.5",
        SQL_USER="data_login",
        SQL_PASSWORD="data_secret",
        CONTROL_SQL_SERVER="",
        CONTROL_SQL_DB="",
        CONTROL_SQL_USER="",
        CONTROL_SQL_PASSWORD="",
    )
    base.update(overrides)
    return Settings(_env_file=None, **base)


def odbc_string_of(settings: Settings) -> str | None:
    """The decoded ODBC connection string the engine would use, or None if not configured."""
    with patch.object(factory, "create_engine") as create:
        engine = factory.create_control_engine(settings)
    if engine is None:
        return None
    url = create.call_args.args[0]
    return urllib.parse.unquote_plus(url.split("odbc_connect=")[1])


class ControlEngineTests(unittest.TestCase):
    def test_not_configured_until_database_login_and_password_are_set(self) -> None:
        self.assertIsNone(odbc_string_of(make_settings()))
        for missing in ("CONTROL_SQL_DB", "CONTROL_SQL_USER", "CONTROL_SQL_PASSWORD"):
            values = dict(
                CONTROL_SQL_DB="ctl", CONTROL_SQL_USER="reader", CONTROL_SQL_PASSWORD="pw"
            )
            values[missing] = ""
            self.assertIsNone(odbc_string_of(make_settings(**values)), missing)

    def test_server_defaults_to_the_data_server(self) -> None:
        odbc = odbc_string_of(
            make_settings(
                CONTROL_SQL_DB="ctl", CONTROL_SQL_USER="reader", CONTROL_SQL_PASSWORD="pw"
            )
        )
        self.assertIn("SERVER=10.0.0.5;", odbc)
        self.assertIn("DATABASE=ctl;", odbc)

    def test_an_explicit_server_wins(self) -> None:
        odbc = odbc_string_of(
            make_settings(
                CONTROL_SQL_SERVER="10.9.9.9",
                CONTROL_SQL_DB="ctl",
                CONTROL_SQL_USER="reader",
                CONTROL_SQL_PASSWORD="pw",
            )
        )
        self.assertIn("SERVER=10.9.9.9;", odbc)

    def test_a_missing_database_fails_fast(self) -> None:
        """The login timeout is short and configurable, so a missing tunnel does not stall workers."""
        settings = make_settings(
            CONTROL_SQL_DB="ctl",
            CONTROL_SQL_USER="reader",
            CONTROL_SQL_PASSWORD="pw",
            DB_CONNECT_TIMEOUT_SECONDS=3,
        )
        with patch.object(factory, "create_engine") as create:
            factory.create_control_engine(settings)
        self.assertEqual(create.call_args.kwargs["connect_args"], {"timeout": 3})
        self.assertEqual(
            Settings(_env_file=None, LANGCHAIN_PROJECT="t").DB_CONNECT_TIMEOUT_SECONDS, 5
        )

    def test_the_data_login_is_never_used(self) -> None:
        odbc = odbc_string_of(
            make_settings(
                CONTROL_SQL_DB="ctl", CONTROL_SQL_USER="reader", CONTROL_SQL_PASSWORD="pw"
            )
        )
        self.assertIn("UID=reader;PWD=pw", odbc)
        self.assertNotIn("data_login", odbc)
        self.assertNotIn("data_secret", odbc)


if __name__ == "__main__":
    unittest.main()
