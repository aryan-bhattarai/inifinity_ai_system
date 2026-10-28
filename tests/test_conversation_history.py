"""Tests for the per-owner conversation history service and its HTTP endpoints.

Covers ``ConversationSummary`` titles (short, truncated with ellipsis, blank gets a default);
``ConversationHistoryService`` (only the caller's conversations, newest first; cursor pagination
without overlap; page size clamped to ``MAX_PAGE_SIZE``; turns returned in order; another user's or
unknown conversation is not found; a malformed conversation id is rejected before the repository is
called); cross-client isolation (the same user id at two clients never sees the other's chats, in
the list or when opening a conversation); and the real routes ``GET /api/conversations`` and
``GET /api/conversations/{id}`` (title and cursor fields, 404 for another user's or another
client's conversation, 422 for bad id or limit, 503 on storage failure, 401 without
authentication).

Production modules under test: ``app.models.conversation_history``,
``app.services.conversation_history_service``, the history repository interface and the routes in
``app.api.main``.

Depends on:
    - ``app.models.conversation_history``, ``app.models.conversation_turn``,
      ``app.repositories.conversation_history_repository``,
      ``app.services.conversation_history_service``: code under test and types.
    - ``app.api.main``, ``app.api.auth``, ``app.services.user_service``: app, auth dependency
      (overridden) and ``UserContext``.
    - ``fastapi.testclient``: HTTP client.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - ``ConversationEndpointTests`` swaps ``main.conversation_history_service`` for one backed by
      the fake repository and restores it on cleanup.
    - The fake repository is keyed by ``ConversationOwner`` (client id and user id), mirroring the
      scoping the SQL enforces; the SQL itself is covered in ``tests/test_conversation_scope.py``.
"""

import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.models.conversation_history import (
    TITLE_MAX_LENGTH,
    UNTITLED_CONVERSATION,
    ConversationOwner,
    ConversationSummary,
    ConversationTurnView,
)
from app.models.conversation_turn import TurnStatus
from app.repositories.conversation_history_repository import (
    ConversationHistoryReadError,
    ConversationHistoryRepository,
)
from app.services.conversation_history_service import (
    MAX_PAGE_SIZE,
    ConversationHistoryService,
    ConversationNotFoundError,
)

NOW = datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc)
CONV_A = "8d4d8f55-6a27-4f0e-9a0b-4a3d3f6c9a11"
CONV_B = "11111111-2222-4333-8444-555555555555"

U1 = ConversationOwner("bank-a", "U1")
U2 = ConversationOwner("bank-a", "U2")
U1_AT_OTHER_BANK = ConversationOwner("bank-b", "U1")  # same user id, different client


def _summary(conversation_id: str, minutes_ago: int, message: str = "hello") -> ConversationSummary:
    """Build a one-turn ``ConversationSummary`` last active ``minutes_ago`` before NOW."""
    when = NOW - timedelta(minutes=minutes_ago)
    return ConversationSummary(conversation_id, message, when, when, 1)


def _turn(turn_id: int, message: str = "q", response: str = "a") -> ConversationTurnView:
    """Build an OK ``ConversationTurnView`` at NOW."""
    return ConversationTurnView(turn_id, message, response, TurnStatus.OK, NOW)


class FakeHistoryRepository(ConversationHistoryRepository):
    """In-memory store keyed by owner (client and user), mirroring the scoping the SQL enforces."""

    def __init__(self) -> None:
        self.summaries: dict[ConversationOwner, list[ConversationSummary]] = {}
        self.turns: dict[tuple[ConversationOwner, str], list[ConversationTurnView]] = {}
        self.fail = False
        self.requested_limits: list[int] = []

    def list_conversations(self, owner, limit, before):
        """Return the owner's summaries newest first, older than ``before``, at most ``limit``."""
        if self.fail:
            raise ConversationHistoryReadError("db down")
        self.requested_limits.append(limit)
        rows = sorted(self.summaries.get(owner, []), key=lambda s: s.last_activity_at, reverse=True)
        if before is not None:
            rows = [r for r in rows if r.last_activity_at < before]
        return rows[:limit]

    def get_turns(self, owner, conversation_id):
        """Return the turns stored for exactly this (owner, conversation) pair."""
        if self.fail:
            raise ConversationHistoryReadError("db down")
        return self.turns.get((owner, conversation_id), [])


class ConversationSummaryTitleTests(unittest.TestCase):
    """How a conversation title is derived from the first message."""

    def test_short_message_is_the_title(self) -> None:
        self.assertEqual(
            _summary(CONV_A, 0, "  What is   our CD ratio? ").title, "What is our CD ratio?"
        )

    def test_long_message_is_truncated_with_ellipsis(self) -> None:
        title = _summary(CONV_A, 0, "x" * 500).title
        self.assertLessEqual(len(title), TITLE_MAX_LENGTH)
        self.assertTrue(title.endswith("…"))

    def test_blank_message_gets_default_title(self) -> None:
        self.assertEqual(_summary(CONV_A, 0, "   ").title, UNTITLED_CONVERSATION)


class ConversationHistoryServiceTests(unittest.TestCase):
    """Service rules (scoping, pagination, validation) over ``FakeHistoryRepository``."""

    def setUp(self) -> None:
        self.repo = FakeHistoryRepository()
        self.service = ConversationHistoryService(self.repo)

    def test_lists_only_the_callers_conversations_newest_first(self) -> None:
        self.repo.summaries[U1] = [_summary(CONV_A, 30), _summary(CONV_B, 5)]
        self.repo.summaries[U2] = [_summary("22222222-2222-4222-8222-222222222222", 1)]

        page = self.service.list_conversations(U1)

        self.assertEqual([i.conversation_id for i in page.items], [CONV_B, CONV_A])
        self.assertIsNone(page.next_before)

    def test_pagination_cursor_walks_all_pages_without_overlap(self) -> None:
        ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(5)]
        self.repo.summaries[U1] = [_summary(cid, n) for n, cid in enumerate(ids)]

        first = self.service.list_conversations(U1, limit=2)
        second = self.service.list_conversations(U1, limit=2, before=first.next_before)
        third = self.service.list_conversations(U1, limit=2, before=second.next_before)

        seen = [i.conversation_id for p in (first, second, third) for i in p.items]
        self.assertEqual(seen, ids)
        self.assertIsNotNone(first.next_before)
        self.assertIsNone(third.next_before)

    def test_page_size_is_clamped(self) -> None:
        self.service.list_conversations(U1, limit=10_000)
        self.service.list_conversations(U1, limit=0)
        self.assertEqual(self.repo.requested_limits, [MAX_PAGE_SIZE + 1, 2])

    def test_get_conversation_returns_turns_in_order(self) -> None:
        self.repo.turns[(U1, CONV_A)] = [_turn(1), _turn(2)]
        turns = self.service.get_conversation(U1, CONV_A.upper())  # case-insensitive ids
        self.assertEqual([t.turn_id for t in turns], [1, 2])

    def test_other_users_conversation_is_not_found(self) -> None:
        self.repo.turns[(U1, CONV_A)] = [_turn(1)]
        with self.assertRaises(ConversationNotFoundError):
            self.service.get_conversation(U2, CONV_A)

    def test_unknown_conversation_is_not_found(self) -> None:
        with self.assertRaises(ConversationNotFoundError):
            self.service.get_conversation(U1, CONV_B)

    def test_malformed_conversation_id_is_rejected_before_the_repository(self) -> None:
        with self.assertRaises(ValueError):
            self.service.get_conversation(U1, "not-a-uuid")

    def test_same_user_id_at_another_client_sees_no_chats(self) -> None:
        self.repo.summaries[U1] = [_summary(CONV_A, 5, "Bank A deposits?")]
        self.assertEqual(self.service.list_conversations(U1_AT_OTHER_BANK).items, ())

    def test_same_user_id_at_another_client_cannot_open_the_conversation(self) -> None:
        self.repo.turns[(U1, CONV_A)] = [_turn(1, "Bank A deposits?", "Rs. 5")]
        with self.assertRaises(ConversationNotFoundError):
            self.service.get_conversation(U1_AT_OTHER_BANK, CONV_A)

    def test_each_client_keeps_its_own_chats_for_the_same_user_id(self) -> None:
        self.repo.summaries[U1] = [_summary(CONV_A, 5, "Bank A question")]
        self.repo.summaries[U1_AT_OTHER_BANK] = [_summary(CONV_B, 5, "Bank B question")]

        a = self.service.list_conversations(U1).items
        b = self.service.list_conversations(U1_AT_OTHER_BANK).items

        self.assertEqual([i.first_message for i in a], ["Bank A question"])
        self.assertEqual([i.first_message for i in b], ["Bank B question"])


class ConversationEndpointTests(unittest.TestCase):
    """Wires the real routes to a fake repository; the JWT user is overridden."""

    @classmethod
    def setUpClass(cls) -> None:
        from app.api import main
        from app.api.auth import get_current_user
        from app.services.user_service import UserContext

        cls.main = main
        cls.auth_dependency = staticmethod(get_current_user)
        cls.users = {
            "U1": UserContext("U1", "Asha", ("001",), client_id="bank-a"),
            "U2": UserContext("U2", "Bikash", ("002",), client_id="bank-a"),
            "U1@bank-b": UserContext("U1", "Binod", ("501",), client_id="bank-b"),
        }
        cls.client = TestClient(main.app)

    def setUp(self) -> None:
        self.repo = FakeHistoryRepository()
        self.repo.summaries[U1] = [_summary(CONV_A, 5, "Deposits today?")]
        self.repo.turns[(U1, CONV_A)] = [_turn(1, "Deposits today?", "Rs. 5")]
        self._original = self.main.conversation_history_service
        self.main.conversation_history_service = ConversationHistoryService(self.repo)
        self.addCleanup(setattr, self.main, "conversation_history_service", self._original)
        self.addCleanup(self.main.app.dependency_overrides.clear)
        self._login("U1")

    def _login(self, user_key: str) -> None:
        self.main.app.dependency_overrides[self.auth_dependency] = lambda: self.users[user_key]

    def test_list_returns_title_and_cursor_fields(self) -> None:
        body = self.client.get("/api/conversations").json()
        self.assertEqual(body["items"][0]["conversation_id"], CONV_A)
        self.assertEqual(body["items"][0]["title"], "Deposits today?")
        self.assertIsNone(body["next_before"])

    def test_get_conversation_returns_turns(self) -> None:
        body = self.client.get(f"/api/conversations/{CONV_A}").json()
        self.assertEqual(body["turns"][0]["assistant_response"], "Rs. 5")
        self.assertEqual(body["turns"][0]["status"], "ok")

    def test_other_users_conversation_returns_404(self) -> None:
        self._login("U2")
        self.assertEqual(self.client.get(f"/api/conversations/{CONV_A}").status_code, 404)
        self.assertEqual(self.client.get("/api/conversations").json()["items"], [])

    def test_same_user_id_at_another_client_sees_nothing(self) -> None:
        self._login("U1@bank-b")
        self.assertEqual(self.client.get("/api/conversations").json()["items"], [])
        self.assertEqual(self.client.get(f"/api/conversations/{CONV_A}").status_code, 404)

    def test_the_owner_comes_from_the_token_user_not_the_request(self) -> None:
        self.repo.summaries[U1_AT_OTHER_BANK] = [_summary(CONV_B, 1, "Bank B secret")]
        body = self.client.get(
            "/api/conversations?client_id=bank-b&user_id=U1",  # ignored: not API parameters
            headers={"X-Client-Id": "bank-b"},
        )
        titles = [item["title"] for item in body.json()["items"]]
        self.assertEqual(titles, ["Deposits today?"])

    def test_malformed_id_returns_422(self) -> None:
        self.assertEqual(self.client.get("/api/conversations/not-a-uuid").status_code, 422)

    def test_limit_out_of_range_returns_422(self) -> None:
        self.assertEqual(self.client.get("/api/conversations?limit=0").status_code, 422)

    def test_storage_failure_returns_503(self) -> None:
        self.repo.fail = True
        self.assertEqual(self.client.get("/api/conversations").status_code, 503)

    def test_requires_authentication(self) -> None:
        self.main.app.dependency_overrides.clear()
        self.assertIn(self.client.get("/api/conversations").status_code, (401, 403))


if __name__ == "__main__":
    unittest.main()
