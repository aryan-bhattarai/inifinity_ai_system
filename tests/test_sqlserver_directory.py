"""Tests for the SQL Server-backed user directory, using SQLite as a stand-in.

Covers ``SqlServerUserDirectory`` (finds clients; looks users up within their client; branch rights
belong to the right client and are returned sorted; unknown user gives None; a hostile username is
only ever a bound value; database errors become ``DirectoryUnavailableError``) and
``UnconfiguredUserDirectory`` (fails closed).

Production module under test: ``app.auth.sqlserver_directory``.

Depends on:
    - ``app.auth.errors``, ``app.auth.sqlserver_directory``: code under test.
    - ``sqlalchemy``: SQLite engine; an attached in-memory database named ``control`` mirrors the
      ``control`` schema (``client``, ``app_user``, ``user_branch_right``).

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - The SQLite DDL mirrors the production control schema columns; keep it in sync.
"""

import unittest

from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import StaticPool

from app.auth.errors import DirectoryUnavailableError
from app.auth.sqlserver_directory import SqlServerUserDirectory, UnconfiguredUserDirectory


def control_engine():
    """SQLite stand-in: an attached database named 'control' mirrors the control schema."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def attach(connection, _record) -> None:
        connection.execute("ATTACH DATABASE ':memory:' AS control")

    with engine.begin() as conn:
        conn.execute(
            text("CREATE TABLE control.client (client_id TEXT PRIMARY KEY, is_active INTEGER)")
        )
        conn.execute(
            text(
                "CREATE TABLE control.app_user (client_id TEXT, user_id TEXT, username TEXT, full_name TEXT, "
                "role TEXT, password_hash TEXT, is_active INTEGER, all_branches INTEGER)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE control.user_branch_right (client_id TEXT, user_id TEXT, branch_code TEXT)"
            )
        )
        conn.execute(text("INSERT INTO control.client VALUES ('bank-a', 1), ('bank-b', 0)"))
        conn.execute(
            text(
                "INSERT INTO control.app_user VALUES "
                "('bank-a', 'A-1', 'ram', 'Ram', 'MANAGER', 'hash-a', 1, 0), "
                "('bank-b', 'B-1', 'ram', 'Ram B', 'MANAGER', 'hash-b', 1, 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO control.user_branch_right VALUES "
                "('bank-a', 'A-1', '022'), ('bank-a', 'A-1', '014'), ('bank-b', 'B-1', '501')"
            )
        )
    return engine


class SqlServerUserDirectoryTests(unittest.TestCase):
    """Lookups and error mapping of ``SqlServerUserDirectory`` over the SQLite control schema."""

    def setUp(self) -> None:
        self.directory = SqlServerUserDirectory(control_engine())

    def test_finds_clients(self) -> None:
        self.assertTrue(self.directory.find_client("bank-a").is_active)
        self.assertFalse(self.directory.find_client("bank-b").is_active)
        self.assertIsNone(self.directory.find_client("bank-z"))

    def test_user_is_looked_up_within_their_client(self) -> None:
        a = self.directory.find_user("bank-a", "ram")
        b = self.directory.find_user("bank-b", "ram")
        self.assertEqual((a.user_id, a.password_hash, a.all_branches), ("A-1", "hash-a", False))
        self.assertEqual((b.user_id, b.password_hash, b.all_branches), ("B-1", "hash-b", True))

    def test_branch_rights_belong_to_the_right_client_and_are_sorted(self) -> None:
        self.assertEqual(self.directory.find_user("bank-a", "ram").branch_codes, ("014", "022"))
        self.assertEqual(self.directory.find_user("bank-b", "ram").branch_codes, ("501",))

    def test_unknown_user_is_none(self) -> None:
        self.assertIsNone(self.directory.find_user("bank-a", "nobody"))
        self.assertIsNone(self.directory.find_user("bank-z", "ram"))

    def test_hostile_username_is_just_a_value(self) -> None:
        self.assertIsNone(self.directory.find_user("bank-a", "ram' OR '1'='1"))

    def test_database_errors_become_directory_unavailable(self) -> None:
        broken = SqlServerUserDirectory(create_engine("sqlite://"))  # no control schema at all
        with self.assertRaises(DirectoryUnavailableError):
            broken.find_client("bank-a")
        with self.assertRaises(DirectoryUnavailableError):
            broken.find_user("bank-a", "ram")

    def test_unconfigured_directory_fails_closed(self) -> None:
        with self.assertRaises(DirectoryUnavailableError):
            UnconfiguredUserDirectory().find_user("bank-a", "ram")


if __name__ == "__main__":
    unittest.main()
