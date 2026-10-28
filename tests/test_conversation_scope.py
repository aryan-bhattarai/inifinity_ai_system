"""Tests that the conversation log is scoped by client AND user at every layer.

Covers the fix for the history leak where lookups used ``user_id`` alone: the same user id at two
clients must never see each other's chats. Checked here:
    - the real INSERT stores ``client_id`` and the real "open one chat" query filters on it
      (run against SQLite, with an attached ``dbo`` schema so the production SQL runs unchanged);
    - the SQL Server-only list query (``TOP``, ``CROSS APPLY``) filters on ``client_id`` in both
      its subquery and its ``CROSS APPLY``, and binds the owner's values (captured, not run);
    - the persistence node and ``DirectTurnLogService`` write the client of the user context;
    - a record cannot be built without a client id.

Production modules under test: ``app.repositories.sqlserver_conversation_repository``,
``app.repositories.sqlserver_conversation_history_repository``,
``app.agent.nodes.persist_conversation_node``, ``app.services.direct_turn_log_service`` and
``app.models.conversation_turn``.

Depends on:
    - ``sqlalchemy`` with SQLite: stand-in database with a ``dbo`` schema.
    - ``tests.test_conversation_log``: ``FakeRepository``, config and calculator helpers.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - The list query cannot run on SQLite; it is verified on its SQL text and bound parameters.
      Run ``database/migration/4_conversation_log_client.sql`` on SQL Server before deploying.
"""

import dataclasses
import sqlite3
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

from langchain_core.messages import HumanMessage
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import StaticPool

from app.agent.nodes.persist_conversation_node import create_persist_conversation_node
from app.models.conversation_history import ConversationOwner
from app.models.conversation_turn import ConversationTurnRecord, TurnStatus
from app.repositories import sqlserver_conversation_history_repository as history_module
from app.repositories.sqlserver_conversation_history_repository import (
    SqlServerConversationHistoryRepository,
)
from app.repositories.sqlserver_conversation_repository import SqlServerConversationRepository
from app.services.direct_turn_log_service import DirectTurnLogService
from tests.test_conversation_log import FakeRepository, _calculator, _config

SAME_CONVERSATION = "8d4d8f55-6a27-4f0e-9a0b-4a3d3f6c9a11"
BANK_A_ASHA = ConversationOwner("bank-a", "0093")
BANK_B_BINOD = ConversationOwner("bank-b", "0093")  # same user id, different client
NO_CLIENT = ConversationOwner("", "0093")

TABLE_DDL = (
    "CREATE TABLE dbo.conversation_turns (turn_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " conversation_id TEXT, client_id TEXT NOT NULL DEFAULT '', user_id TEXT, user_full_name TEXT,"
    " user_message TEXT, assistant_response TEXT, route TEXT, status TEXT, created_at TEXT,"
    " latency_ms INT, input_tokens INT, output_tokens INT, total_tokens INT, cost_usd TEXT,"
    " models_used TEXT, llm_calls TEXT, pricing_version TEXT)"
)


def _record(client_id: str, user_id: str, message: str, conversation_id: str = SAME_CONVERSATION):
    """A zero-cost OK record for the given owner."""
    return ConversationTurnRecord(
        conversation_id=conversation_id,
        client_id=client_id,
        user_id=user_id,
        user_full_name="Name",
        user_message=message,
        assistant_response=f"answer to {message}",
        route="balance_executor",
        status=TurnStatus.OK,
        created_at=datetime(2026, 10, 28, 9, 0, tzinfo=timezone.utc),
        latency_ms=1,
        input_tokens=0,
        output_tokens=0,
        cost_usd=Decimal(0),
        models_used=(),
        llm_calls=(),
        pricing_version="v1",
    )


class RealSqlScopeTests(unittest.TestCase):
    """The production INSERT and open-one-chat SQL, run on SQLite with a ``dbo`` schema."""

    def setUp(self) -> None:
        sqlite3.register_adapter(Decimal, str)
        self.engine = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )

        @event.listens_for(self.engine, "connect")
        def attach(connection, _record) -> None:
            connection.execute("ATTACH DATABASE ':memory:' AS dbo")

        with self.engine.begin() as conn:
            conn.execute(text(TABLE_DDL))

        # SQLite hands timestamps back as text, SQL Server as datetime: convert for the stand-in.
        def as_utc(value):
            parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
            return parsed.replace(tzinfo=timezone.utc)

        patcher = patch.object(history_module, "_as_utc", as_utc)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.writer = SqlServerConversationRepository(self.engine)
        self.reader = SqlServerConversationHistoryRepository(self.engine)

    def test_insert_stores_the_client_id(self) -> None:
        self.writer.add(_record("bank-a", "0093", "q"))
        with self.engine.connect() as conn:
            row = conn.execute(text("SELECT client_id, user_id FROM dbo.conversation_turns")).one()
        self.assertEqual((row.client_id, row.user_id), ("bank-a", "0093"))

    def test_open_one_chat_returns_only_the_owners_turns(self) -> None:
        self.writer.add(_record("bank-a", "0093", "bank A question"))
        self.writer.add(_record("bank-b", "0093", "bank B question"))

        a = self.reader.get_turns(BANK_A_ASHA, SAME_CONVERSATION)
        b = self.reader.get_turns(BANK_B_BINOD, SAME_CONVERSATION)

        self.assertEqual([t.user_message for t in a], ["bank A question"])
        self.assertEqual([t.user_message for t in b], ["bank B question"])

    def test_the_other_client_cannot_open_a_conversation_it_does_not_own(self) -> None:
        self.writer.add(_record("bank-a", "0093", "bank A only"))
        self.assertEqual(self.reader.get_turns(BANK_B_BINOD, SAME_CONVERSATION), [])

    def test_a_session_without_client_cannot_open_a_clients_conversation(self) -> None:
        self.writer.add(_record("bank-a", "0093", "bank A only"))
        self.assertEqual(self.reader.get_turns(NO_CLIENT, SAME_CONVERSATION), [])

    def test_legacy_rows_without_a_client_stay_with_the_no_client_owner(self) -> None:
        self.writer.add(_record("", "0093", "demo question"))
        self.assertEqual(len(self.reader.get_turns(NO_CLIENT, SAME_CONVERSATION)), 1)
        self.assertEqual(self.reader.get_turns(BANK_A_ASHA, SAME_CONVERSATION), [])


class ListQueryScopeTests(unittest.TestCase):
    """The SQL Server list query cannot run on SQLite, so its text and parameters are checked."""

    def capture(self, owner: ConversationOwner, before: datetime | None = None):
        connection = MagicMock()
        connection.execute.return_value.all.return_value = []
        engine = MagicMock()
        engine.connect.return_value.__enter__.return_value = connection
        SqlServerConversationHistoryRepository(engine).list_conversations(owner, 5, before)
        statement, params = connection.execute.call_args.args
        return str(statement), params

    def test_both_the_subquery_and_the_cross_apply_filter_on_the_client(self) -> None:
        sql, _ = self.capture(BANK_A_ASHA)
        self.assertEqual(sql.count("client_id = :client_id"), 2)
        self.assertEqual(sql.count("user_id = :user_id"), 2)

    def test_the_owners_values_are_bound_not_interpolated(self) -> None:
        sql, params = self.capture(BANK_B_BINOD)
        self.assertEqual((params["client_id"], params["user_id"]), ("bank-b", "0093"))
        self.assertNotIn("bank-b", sql)

    def test_a_hostile_client_id_is_only_a_bound_value(self) -> None:
        hostile = ConversationOwner("x' OR '1'='1", "0093")
        sql, params = self.capture(hostile)
        self.assertNotIn("OR '1'='1", sql)
        self.assertEqual(params["client_id"], "x' OR '1'='1")

    def test_the_cursor_variant_keeps_the_client_filter(self) -> None:
        sql, params = self.capture(BANK_A_ASHA, before=datetime(2026, 10, 28, tzinfo=timezone.utc))
        self.assertIn("HAVING MAX(created_at) < :before", sql)
        self.assertEqual(sql.count("client_id = :client_id"), 2)
        self.assertEqual(params["client_id"], "bank-a")


class WritersRecordTheClientTests(unittest.TestCase):
    def test_the_persistence_node_stores_the_client_of_the_user_context(self) -> None:
        repo = FakeRepository()
        node = create_persist_conversation_node(repo, _calculator())
        state = {
            "messages": [HumanMessage(content="deposits?")],
            "final_output": "Rs. 5",
            "route": "balance_executor",
            "user_context": {"user_id": "0093", "full_name": "Asha", "client_id": "bank-a"},
        }
        node(state, _config(datetime.now(timezone.utc)))
        (record,) = repo.records
        self.assertEqual((record.client_id, record.user_id), ("bank-a", "0093"))

    def test_a_context_without_a_client_is_recorded_as_no_client(self) -> None:
        repo = FakeRepository()
        node = create_persist_conversation_node(repo, _calculator())
        state = {
            "messages": [HumanMessage(content="q")],
            "final_output": "a",
            "route": "r",
            "user_context": {"user_id": "0093", "full_name": "Demo"},
        }
        node(state, _config(datetime.now(timezone.utc)))
        self.assertEqual(repo.records[0].client_id, "")

    def test_quick_questions_and_failed_turns_store_the_client(self) -> None:
        repo = FakeRepository()
        service = DirectTurnLogService(repo, logger=MagicMock())
        started = datetime.now(timezone.utc)
        service.log_quick_question("bank-a", "0093", "Asha", "q", "a", started, "q1")
        service.log_failed_turn("bank-b", "0093", "Binod", started, SAME_CONVERSATION)
        self.assertEqual([r.client_id for r in repo.records], ["bank-a", "bank-b"])

    def test_a_record_cannot_be_built_without_a_client_id(self) -> None:
        fields = {f.name for f in dataclasses.fields(ConversationTurnRecord)}
        self.assertIn("client_id", fields)
        with self.assertRaises(TypeError):
            ConversationTurnRecord(  # type: ignore[call-arg]
                conversation_id="c",
                user_id="u",
                user_full_name="n",
                user_message="q",
                assistant_response="a",
                route="r",
                status=TurnStatus.OK,
                created_at=datetime.now(timezone.utc),
                latency_ms=1,
                input_tokens=0,
                output_tokens=0,
                cost_usd=Decimal(0),
                models_used=(),
                llm_calls=(),
                pricing_version="v",
            )


if __name__ == "__main__":
    unittest.main()
