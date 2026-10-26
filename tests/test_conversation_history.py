import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.models.conversation_history import (
    TITLE_MAX_LENGTH,
    UNTITLED_CONVERSATION,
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


def _summary(conversation_id: str, minutes_ago: int, message: str = "hello") -> ConversationSummary:
    when = NOW - timedelta(minutes=minutes_ago)
    return ConversationSummary(conversation_id, message, when, when, 1)


def _turn(turn_id: int, message: str = "q", response: str = "a") -> ConversationTurnView:
    return ConversationTurnView(turn_id, message, response, TurnStatus.OK, NOW)


class FakeHistoryRepository(ConversationHistoryRepository):
    """In-memory store keyed by user, mirroring the per-user scoping the SQL enforces."""

    def __init__(self) -> None:
        self.summaries: dict[str, list[ConversationSummary]] = {}
        self.turns: dict[tuple[str, str], list[ConversationTurnView]] = {}
        self.fail = False
        self.requested_limits: list[int] = []

    def list_conversations(self, user_id, limit, before):
        if self.fail:
            raise ConversationHistoryReadError("db down")
        self.requested_limits.append(limit)
        rows = sorted(self.summaries.get(user_id, []), key=lambda s: s.last_activity_at, reverse=True)
        if before is not None:
            rows = [r for r in rows if r.last_activity_at < before]
        return rows[:limit]

    def get_turns(self, user_id, conversation_id):
        if self.fail:
            raise ConversationHistoryReadError("db down")
        return self.turns.get((user_id, conversation_id), [])


class ConversationSummaryTitleTests(unittest.TestCase):
    def test_short_message_is_the_title(self) -> None:
        self.assertEqual(_summary(CONV_A, 0, "  What is   our CD ratio? ").title, "What is our CD ratio?")

    def test_long_message_is_truncated_with_ellipsis(self) -> None:
        title = _summary(CONV_A, 0, "x" * 500).title
        self.assertLessEqual(len(title), TITLE_MAX_LENGTH)
        self.assertTrue(title.endswith("…"))

    def test_blank_message_gets_default_title(self) -> None:
        self.assertEqual(_summary(CONV_A, 0, "   ").title, UNTITLED_CONVERSATION)


class ConversationHistoryServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = FakeHistoryRepository()
        self.service = ConversationHistoryService(self.repo)

    def test_lists_only_the_callers_conversations_newest_first(self) -> None:
        self.repo.summaries["U1"] = [_summary(CONV_A, 30), _summary(CONV_B, 5)]
        self.repo.summaries["U2"] = [_summary("22222222-2222-4222-8222-222222222222", 1)]

        page = self.service.list_conversations("U1")

        self.assertEqual([i.conversation_id for i in page.items], [CONV_B, CONV_A])
        self.assertIsNone(page.next_before)

    def test_pagination_cursor_walks_all_pages_without_overlap(self) -> None:
        ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(5)]
        self.repo.summaries["U1"] = [_summary(cid, n) for n, cid in enumerate(ids)]

        first = self.service.list_conversations("U1", limit=2)
        second = self.service.list_conversations("U1", limit=2, before=first.next_before)
        third = self.service.list_conversations("U1", limit=2, before=second.next_before)

        seen = [i.conversation_id for p in (first, second, third) for i in p.items]
        self.assertEqual(seen, ids)
        self.assertIsNotNone(first.next_before)
        self.assertIsNone(third.next_before)

    def test_page_size_is_clamped(self) -> None:
        self.service.list_conversations("U1", limit=10_000)
        self.service.list_conversations("U1", limit=0)
        self.assertEqual(self.repo.requested_limits, [MAX_PAGE_SIZE + 1, 2])

    def test_get_conversation_returns_turns_in_order(self) -> None:
        self.repo.turns[("U1", CONV_A)] = [_turn(1), _turn(2)]
        turns = self.service.get_conversation("U1", CONV_A.upper())  # case-insensitive ids
        self.assertEqual([t.turn_id for t in turns], [1, 2])

    def test_other_users_conversation_is_not_found(self) -> None:
        self.repo.turns[("U1", CONV_A)] = [_turn(1)]
        with self.assertRaises(ConversationNotFoundError):
            self.service.get_conversation("U2", CONV_A)

    def test_unknown_conversation_is_not_found(self) -> None:
        with self.assertRaises(ConversationNotFoundError):
            self.service.get_conversation("U1", CONV_B)

    def test_malformed_conversation_id_is_rejected_before_the_repository(self) -> None:
        with self.assertRaises(ValueError):
            self.service.get_conversation("U1", "not-a-uuid")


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
            "U1": UserContext("U1", "Asha", ("001",)),
            "U2": UserContext("U2", "Bikash", ("002",)),
        }
        cls.client = TestClient(main.app)

    def setUp(self) -> None:
        self.repo = FakeHistoryRepository()
        self.repo.summaries["U1"] = [_summary(CONV_A, 5, "Deposits today?")]
        self.repo.turns[("U1", CONV_A)] = [_turn(1, "Deposits today?", "Rs. 5")]
        self._original = self.main.conversation_history_service
        self.main.conversation_history_service = ConversationHistoryService(self.repo)
        self.addCleanup(setattr, self.main, "conversation_history_service", self._original)
        self.addCleanup(self.main.app.dependency_overrides.clear)
        self._login("U1")

    def _login(self, user_id: str) -> None:
        self.main.app.dependency_overrides[self.auth_dependency] = lambda: self.users[user_id]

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
