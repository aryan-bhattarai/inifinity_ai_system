"""Tests for the operator scripts: user management, the least-privilege login and env helpers.

Covers ``scripts.manage_control_db`` on SQLite (an attached database named ``control`` mirrors the
schema): clients and users are created with hashed passwords that the real login hasher verifies;
duplicates, unknown clients, short passwords, missing scope and malformed values are refused;
passwords, active flags, all-branches rights and individual branch rights can be changed; hostile
input is only ever a bound value. Covers ``scripts.create_app_login``: the SELECT grant list covers
every view and table the application code and the quick-question SQL read (so a new query cannot
silently break the least-privilege login), and the env-file helpers keep line endings. Covers
``scripts.admin_db`` credential lookup.

Production modules under test: ``scripts.manage_control_db``, ``scripts.create_app_login``,
``scripts.admin_db``.

Depends on:
    - ``sqlalchemy`` with SQLite: stand-in for the ``control`` schema.
    - ``app.auth.password``: ``ScryptPasswordHasher`` to verify stored hashes.

Used by:
    - pytest / ``unittest`` discovery.
"""

import os
import pathlib
import re
import tempfile
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import StaticPool

from app.auth.password import ScryptPasswordHasher
from scripts import admin_db, create_app_login, manage_control_db
from scripts.manage_control_db import ManageError

ROOT = pathlib.Path(__file__).resolve().parents[1]
GOOD_PASSWORD = "a-long-enough-password"


def control_engine():
    """SQLite with an attached ``control`` schema holding the three control tables."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def attach(connection, _record) -> None:
        connection.execute("ATTACH DATABASE ':memory:' AS control")

    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE control.client (client_id TEXT PRIMARY KEY, display_name TEXT NOT NULL,"
                " is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE control.app_user (client_id TEXT, user_id TEXT, username TEXT,"
                " full_name TEXT, role TEXT, password_hash TEXT, is_active INTEGER NOT NULL DEFAULT 1,"
                " all_branches INTEGER NOT NULL DEFAULT 0, created_at TEXT,"
                " PRIMARY KEY (client_id, user_id), UNIQUE (client_id, username))"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE control.user_branch_right (client_id TEXT, user_id TEXT, branch_code TEXT,"
                " PRIMARY KEY (client_id, user_id, branch_code))"
            )
        )
    return engine


class ManageControlDbTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = control_engine()
        with self.engine.begin() as conn:
            manage_control_db.add_client(conn, "bank-a", "Bank A")

    def new_user(self, conn, **overrides) -> None:
        values = dict(
            client_id="bank-a",
            user_id="0201",
            username="sita",
            full_name="Sita Sharma",
            password=GOOD_PASSWORD,
            branches=("014", "022"),
        )
        values.update(overrides)
        manage_control_db.add_user(conn, **values)

    def row(self, sql: str, **params):
        with self.engine.connect() as conn:
            return conn.execute(text(sql), params).first()

    def test_add_client_is_idempotent(self) -> None:
        with self.engine.begin() as conn:
            self.assertFalse(manage_control_db.add_client(conn, "bank-a", "Bank A again"))
            self.assertTrue(manage_control_db.add_client(conn, "bank-b", "Bank B"))
        self.assertEqual(
            self.row("SELECT display_name FROM control.client WHERE client_id='bank-a'")[0],
            "Bank A",
        )

    def test_invalid_client_values_are_refused(self) -> None:
        with self.engine.begin() as conn:
            for bad in ("", "has space", "x" * 65, "a;b"):
                with self.assertRaises(ManageError, msg=bad):
                    manage_control_db.add_client(conn, bad, "Name")
            with self.assertRaises(ManageError):
                manage_control_db.add_client(conn, "ok-id", "  ")

    def test_add_user_stores_a_verifiable_hash_and_the_branch_rights(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
        stored = self.row("SELECT password_hash, all_branches, role FROM control.app_user")
        self.assertTrue(ScryptPasswordHasher().verify(GOOD_PASSWORD, stored[0]))
        self.assertNotIn(GOOD_PASSWORD, stored[0])
        self.assertEqual((stored[1], stored[2]), (0, "BRANCH_MANAGER"))
        with self.engine.connect() as conn:
            codes = (
                conn.execute(text("SELECT branch_code FROM control.user_branch_right ORDER BY 1"))
                .scalars()
                .all()
            )
        self.assertEqual(codes, ["014", "022"])

    def test_head_office_user(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn, all_branches=True, branches=(), role="HEAD_OFFICE")
        self.assertEqual(
            self.row("SELECT all_branches, role FROM control.app_user")[:], (1, "HEAD_OFFICE")
        )

    def test_bad_users_are_refused(self) -> None:
        cases = {
            "short password": dict(password="short"),
            "no scope": dict(branches=()),
            "bad branch": dict(branches=("0 1",)),
            "unknown client": dict(client_id="nobody"),
            "blank name": dict(full_name=" "),
            "quote in username": dict(username="a'b"),
        }
        for label, override in cases.items():
            with self.engine.begin() as conn, self.assertRaises(ManageError, msg=label):
                self.new_user(conn, **override)

    def test_duplicates_are_refused_per_client(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            manage_control_db.add_client(conn, "bank-b", "Bank B")
            with self.assertRaises(ManageError):
                self.new_user(conn, user_id="0999")  # same username
            with self.assertRaises(ManageError):
                self.new_user(conn, username="other")  # same user id
            self.new_user(conn, client_id="bank-b")  # the same ids at another client are fine

    def test_set_password(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            manage_control_db.set_password(conn, "bank-a", "sita", "another-long-password")
        stored = self.row("SELECT password_hash FROM control.app_user")[0]
        hasher = ScryptPasswordHasher()
        self.assertTrue(hasher.verify("another-long-password", stored))
        self.assertFalse(hasher.verify(GOOD_PASSWORD, stored))

    def test_set_password_refuses_short_ones_and_unknown_users(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            with self.assertRaises(ManageError):
                manage_control_db.set_password(conn, "bank-a", "sita", "short")
            with self.assertRaises(ManageError):
                manage_control_db.set_password(conn, "bank-a", "nobody", GOOD_PASSWORD)

    def test_activate_and_deactivate(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            manage_control_db.set_user_active(conn, "bank-a", "sita", False)
            manage_control_db.set_client_active(conn, "bank-a", False)
        self.assertEqual(self.row("SELECT is_active FROM control.app_user")[0], 0)
        self.assertEqual(self.row("SELECT is_active FROM control.client")[0], 0)
        with self.engine.begin() as conn:
            manage_control_db.set_user_active(conn, "bank-a", "sita", True)
        self.assertEqual(self.row("SELECT is_active FROM control.app_user")[0], 1)

    def test_grant_and_revoke_branch(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            manage_control_db.grant_branch(conn, "bank-a", "sita", "031")
            manage_control_db.grant_branch(conn, "bank-a", "sita", "031")  # twice: no duplicate
            manage_control_db.revoke_branch(conn, "bank-a", "sita", "014")
        with self.engine.connect() as conn:
            codes = (
                conn.execute(text("SELECT branch_code FROM control.user_branch_right ORDER BY 1"))
                .scalars()
                .all()
            )
        self.assertEqual(codes, ["022", "031"])

    def test_all_branches_flag(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            manage_control_db.set_all_branches(conn, "bank-a", "sita", True)
        self.assertEqual(self.row("SELECT all_branches FROM control.app_user")[0], 1)

    def test_rights_belong_to_the_right_client(self) -> None:
        with self.engine.begin() as conn:
            manage_control_db.add_client(conn, "bank-b", "Bank B")
            self.new_user(conn)
            self.new_user(conn, client_id="bank-b", branches=("501",))
            manage_control_db.revoke_branch(conn, "bank-b", "sita", "014")  # not theirs: no effect
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("SELECT client_id, branch_code FROM control.user_branch_right ORDER BY 1, 2")
            ).all()
        self.assertEqual(
            [tuple(r) for r in rows], [("bank-a", "014"), ("bank-a", "022"), ("bank-b", "501")]
        )

    def test_listings(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            clients = manage_control_db.list_clients(conn)
            users = manage_control_db.list_users(conn, "bank-a")
        self.assertEqual(clients, [("bank-a", "Bank A", 1, 1)])
        self.assertEqual(users[0][0], "sita")
        self.assertEqual(users[0][-1], "014,022")

    def test_hostile_values_are_only_bound_values(self) -> None:
        with self.engine.begin() as conn:
            self.new_user(conn)
            with self.assertRaises(ManageError):
                manage_control_db.set_user_active(conn, "bank-a' OR '1'='1", "sita", False)
        self.assertEqual(self.row("SELECT is_active FROM control.app_user")[0], 1)

    def test_the_cli_grammar(self) -> None:
        parser = manage_control_db.build_parser()
        args = parser.parse_args(
            [
                "add-user",
                "--client",
                "c",
                "--user-id",
                "1",
                "--username",
                "u",
                "--full-name",
                "N",
                "--branches",
                "001,002",
            ]
        )
        self.assertEqual(
            (args.command, args.branches, args.all_branches), ("add-user", "001,002", False)
        )
        with self.assertRaises(SystemExit):
            parser.parse_args(
                [
                    "add-user",
                    "--client",
                    "c",
                    "--user-id",
                    "1",
                    "--username",
                    "u",
                    "--full-name",
                    "N",
                ]
            )


class AppLoginTests(unittest.TestCase):
    def test_the_grant_list_covers_everything_the_application_reads(self) -> None:
        pattern = re.compile(
            r"(?:FROM|JOIN)\s+(vw_\w+|DIM_\w+|dbo\.conversation_turns)", re.IGNORECASE
        )
        sources = list((ROOT / "app").rglob("*.py")) + list(
            (ROOT / "database" / "quick-questions-answers").glob("*.sql")
        )
        used = {
            match.group(1).replace("dbo.", "")
            for path in sources
            for match in pattern.finditer(path.read_text(encoding="utf-8"))
        }
        granted = {name.replace("dbo.", "") for name in create_app_login.READ_OBJECTS}
        self.assertTrue(used, "expected to find the objects the app queries")
        self.assertEqual(used - granted, set(), "the app reads objects the login cannot select")

    def test_no_write_rights_or_core_tables_are_granted(self) -> None:
        for name in create_app_login.READ_OBJECTS:
            self.assertTrue(name.startswith("dbo."))
        joined = " ".join(create_app_login.READ_OBJECTS).upper()
        for forbidden in ("USERS", "USER_RIGHTS", "FACT_", "AGG_", "CONTROL"):
            self.assertNotIn(forbidden, joined)

    def test_env_helpers_keep_line_endings(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / ".env"
            path.write_bytes(b"A=1\r\nSQL_USER=old\r\nSQL_PASSWORD=pw\r\n")
            create_app_login.set_env_values(path, {"SQL_USER": "new", "EXTRA": "x"})
            content = path.read_bytes().decode()
        self.assertEqual(content, "A=1\r\nSQL_USER=new\r\nSQL_PASSWORD=pw\r\nEXTRA=x\r\n")
        self.assertEqual(create_app_login.read_env_value(content, "SQL_USER"), "new")
        self.assertEqual(create_app_login.read_env_value(content, "MISSING"), "")


class AdminCredentialsTests(unittest.TestCase):
    def test_reads_the_environment(self) -> None:
        env = {admin_db.ADMIN_USER_ENV: "adm", admin_db.ADMIN_PASSWORD_ENV: "pw"}
        with patch.dict(os.environ, env):
            self.assertEqual(admin_db.admin_credentials(), ("adm", "pw"))

    def test_exits_without_credentials_when_there_is_no_terminal(self) -> None:
        with patch.dict(os.environ, {}, clear=True), patch("sys.stdin.isatty", return_value=False):
            with self.assertRaises(SystemExit):
                admin_db.admin_credentials()


if __name__ == "__main__":
    unittest.main()
