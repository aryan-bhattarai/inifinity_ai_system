"""Tests for persisting one log row per conversation turn (tokens, cost, model, latency, status).

Covers ``persist_conversation_node`` (records user, tokens, cost, model and latency; an input
violation withholds the raw message while an output violation keeps the sanitized input; a missing
usage collector or conversation id still persists; a repository failure never raises into the
graph; no repository means no-op) and ``SqlServerConversationRepository`` against SQLite (one
INSERT per turn; database errors become the domain ``ConversationLogWriteError``).

Production modules under test: ``app.agent.nodes.persist_conversation_node``,
``app.repositories.conversation_repository``,
``app.repositories.sqlserver_conversation_repository``, ``app.models.conversation_turn``,
``app.usage.pricing`` and ``app.usage.models``.

Depends on:
    - ``app.agent.config_keys``, ``app.agent.nodes.persist_conversation_node``: node and config
      keys.
    - ``app.models.conversation_turn``, ``app.repositories.*``: record and repository types.
    - ``app.security.models``, ``app.usage.*``: violation types, usage and pricing for cost.
    - ``sqlalchemy``: in-memory SQLite engine standing in for SQL Server.
    - ``langchain_core``: message types.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - The SQLite DDL in the repository test mirrors the migration's columns; keep it in sync.
"""

import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import create_engine, text

from app.agent.config_keys import (
    CONVERSATION_ID_KEY,
    TURN_STARTED_AT_KEY,
    USAGE_COLLECTOR_KEY,
)
from app.agent.nodes.persist_conversation_node import (
    BLOCKED_MESSAGE_PLACEHOLDER,
    create_persist_conversation_node,
)
from app.models.conversation_turn import ConversationTurnRecord, TurnStatus
from app.repositories.conversation_repository import (
    ConversationLogRepository,
    ConversationLogWriteError,
)
from app.repositories.sqlserver_conversation_repository import (
    SqlServerConversationRepository,
)
from app.security.models import ViolationType
from app.usage.models import LLMCallUsage
from app.usage.pricing import CostCalculator, ModelPrice, PricingTable

USER_CONTEXT = {
    "user_id": "U1",
    "full_name": "Asha Rai",
    "allowed_branches": ["001"],
    "client_id": "bank-a",
}


class FakeRepository(ConversationLogRepository):
    """Collect added records; raise ``ConversationLogWriteError`` when ``fail`` is set."""

    def __init__(self, fail: bool = False) -> None:
        self.records: list[ConversationTurnRecord] = []
        self.fail = fail

    def add(self, record: ConversationTurnRecord) -> None:
        """Store the record, or raise if configured to fail."""
        if self.fail:
            raise ConversationLogWriteError("db down")
        self.records.append(record)


class FakeCollector:
    """Stand-in for the usage collector: exposes a fixed tuple of calls."""

    def __init__(self, calls: tuple[LLMCallUsage, ...]) -> None:
        self.calls = calls


def _calculator() -> CostCalculator:
    """Cost calculator priced for ``gpt-4o-mini`` only (0.15 input, 0.60 output per million)."""
    pricing = PricingTable({"gpt-4o-mini": ModelPrice(Decimal("0.15"), Decimal("0.60"))}, "v1")
    return CostCalculator(pricing)


def _config(started: datetime, calls: tuple[LLMCallUsage, ...] = ()) -> dict[str, Any]:
    """Build the LangGraph config: conversation id, turn start time, fake usage collector."""
    return {
        "configurable": {
            CONVERSATION_ID_KEY: "8d4d8f55-6a27-4f0e-9a0b-4a3d3f6c9a11",
            TURN_STARTED_AT_KEY: started,
            USAGE_COLLECTOR_KEY: FakeCollector(calls),
        }
    }


class PersistConversationNodeTests(unittest.TestCase):
    """Behaviour of the persist node over ``FakeRepository``."""

    def setUp(self) -> None:
        self.repo = FakeRepository()
        self.node = create_persist_conversation_node(self.repo, _calculator())
        self.started = datetime.now(timezone.utc) - timedelta(seconds=2)

    def _state(self, **overrides: Any) -> dict[str, Any]:
        state: dict[str, Any] = {
            "messages": [
                HumanMessage(content="balance of branch 001?"),
                AIMessage(content="It is 5"),
            ],
            "user_context": USER_CONTEXT,
            "route": "balance_executor",
            "final_output": "It is 5",
        }
        state.update(overrides)
        return state

    def test_records_user_tokens_cost_model_and_latency(self) -> None:
        calls = (LLMCallUsage("gpt-4o-mini", 400, 100), LLMCallUsage("gpt-4o-mini", 600, 0))
        self.node(self._state(), _config(self.started, calls))

        (record,) = self.repo.records
        self.assertEqual(record.user_id, "U1")
        self.assertEqual(record.user_full_name, "Asha Rai")
        self.assertEqual(record.user_message, "balance of branch 001?")
        self.assertEqual(record.assistant_response, "It is 5")
        self.assertEqual(record.input_tokens, 1000)
        self.assertEqual(record.output_tokens, 100)
        self.assertEqual(record.total_tokens, 1100)
        self.assertEqual(record.cost_usd, Decimal("0.00021000"))
        self.assertEqual(record.models_used, ("gpt-4o-mini",))
        self.assertEqual(record.status, TurnStatus.OK)
        self.assertGreaterEqual(record.latency_ms, 2000)
        self.assertEqual(record.conversation_id, "8d4d8f55-6a27-4f0e-9a0b-4a3d3f6c9a11")

    def test_input_violation_withholds_raw_message(self) -> None:
        state = self._state(route="", security_violation=ViolationType.INPUT_VIOLATION)
        self.node(state, _config(self.started))

        (record,) = self.repo.records
        self.assertEqual(record.status, TurnStatus.SECURITY_BLOCKED)
        self.assertEqual(record.user_message, BLOCKED_MESSAGE_PLACEHOLDER)

    def test_output_violation_keeps_sanitized_input(self) -> None:
        state = self._state(security_violation=ViolationType.OUTPUT_VIOLATION)
        self.node(state, _config(self.started))

        (record,) = self.repo.records
        self.assertEqual(record.status, TurnStatus.SECURITY_BLOCKED)
        self.assertEqual(record.user_message, "balance of branch 001?")

    def test_missing_collector_and_conversation_id_still_persist(self) -> None:
        self.node(self._state(), {"configurable": {}})

        (record,) = self.repo.records
        self.assertEqual(record.total_tokens, 0)
        self.assertTrue(record.conversation_id)

    def test_repository_failure_never_raises(self) -> None:
        node = create_persist_conversation_node(FakeRepository(fail=True), _calculator())
        self.assertEqual(node(self._state(), _config(self.started)), {})

    def test_no_repository_is_a_noop(self) -> None:
        node = create_persist_conversation_node(None, _calculator())
        self.assertEqual(node(self._state(), _config(self.started)), {})


class SqlServerConversationRepositoryTests(unittest.TestCase):
    """Exercises the INSERT against sqlite; DDL here mirrors the migration's columns."""

    def setUp(self) -> None:
        sqlite3.register_adapter(Decimal, str)  # pyodbc binds Decimal natively; sqlite3 does not
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE conversation_turns (turn_id INTEGER PRIMARY KEY, conversation_id TEXT,"
                    " client_id TEXT, user_id TEXT, user_full_name TEXT, user_message TEXT, assistant_response TEXT,"
                    " route TEXT, status TEXT, created_at TEXT, latency_ms INT, input_tokens INT,"
                    " output_tokens INT, total_tokens INT, cost_usd TEXT, models_used TEXT,"
                    " llm_calls TEXT, pricing_version TEXT)"
                )
            )
        # sqlite has no schema; strip the dbo. prefix so the real statement can run.
        from app.repositories import sqlserver_conversation_repository as module

        self._original_sql = module.INSERT_TURN_SQL
        module.INSERT_TURN_SQL = text(str(self._original_sql).replace("dbo.", ""))
        self.addCleanup(setattr, module, "INSERT_TURN_SQL", self._original_sql)

    def test_inserts_one_row_per_turn(self) -> None:
        calc = _calculator()
        turn = calc.calculate([LLMCallUsage("gpt-4o-mini", 400, 100)])
        record = ConversationTurnRecord(
            conversation_id="c1",
            client_id="bank-a",
            user_id="U1",
            user_full_name="Asha Rai",
            user_message="q",
            assistant_response="a",
            route="balance_executor",
            status=TurnStatus.OK,
            created_at=datetime.now(timezone.utc),
            latency_ms=12,
            input_tokens=turn.input_tokens,
            output_tokens=turn.output_tokens,
            cost_usd=turn.total_cost_usd,
            models_used=turn.models_used,
            llm_calls=turn.calls,
            pricing_version=turn.pricing_version,
        )
        SqlServerConversationRepository(self.engine).add(record)

        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT client_id, user_id, total_tokens, models_used, llm_calls"
                    " FROM conversation_turns"
                )
            ).one()
        self.assertEqual((row.client_id, row.user_id), ("bank-a", "U1"))
        self.assertEqual(row.total_tokens, 500)
        self.assertEqual(json.loads(row.models_used), ["gpt-4o-mini"])
        self.assertEqual(json.loads(row.llm_calls)[0]["input_tokens"], 400)

    def test_database_error_becomes_domain_error(self) -> None:
        broken = create_engine("sqlite://")  # no table
        record = ConversationTurnRecord(
            "c1",
            "bank-a",
            "U1",
            "n",
            "q",
            "a",
            "r",
            TurnStatus.OK,
            datetime.now(timezone.utc),
            1,
            0,
            0,
            Decimal(0),
            (),
            (),
            "v",
        )
        with self.assertRaises(ConversationLogWriteError):
            SqlServerConversationRepository(broken).add(record)


if __name__ == "__main__":
    unittest.main()
