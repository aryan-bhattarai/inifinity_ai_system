"""Tests for tenant and branch isolation: user rights, data-source resolution, tools and prompts.

Covers ``UserContext`` branch checks (head office may query any branch, branch users only their
rights, single-branch users are scoped, users with no rights get nothing), the data-source resolver
(listed clients served case-insensitively, others refused, sessions without a client keep working,
empty config serves none), tool isolation in ``app.tools.copomis_tools`` (nothing runs without a
user context; the data source follows the user's client; unknown client denied; queries are
filtered to the user's branches and another branch is unreachable; head office gets no branch
filter; metadata tools are also tenant-bound), ``build_turn_config`` (memory key scoped to client;
legacy sessions still scoped to user and scope; user context carries client and scope) and the
prompt branch context text.

Production modules under test: ``app.services.user_service``, ``app.tenancy.data_source``,
``app.tools.copomis_tools``, ``app.agent.turn_config``, ``app.agent.utils``.

Depends on:
    - ``app.agent.turn_config``, ``app.agent.utils``, ``app.services.user_service``,
      ``app.tenancy.data_source``, ``app.usage.callback``: code under test.
    - ``app.tools.copomis_tools``: loaded with ``importlib`` because ``app.tools`` re-exports a
      list with the same name.
    - ``unittest.mock``: replaces the data-source resolver and the data service.

Used by:
    - pytest / ``unittest`` discovery.
"""

import importlib
import json
import unittest
from unittest.mock import MagicMock, patch

from app.agent.turn_config import build_turn_config
from app.agent.utils import format_branch_context
from app.services.user_service import UserContext
from app.tenancy.data_source import (
    SingleDatabaseResolver,
    UnknownDataSourceError,
    parse_client_ids,
)
from app.usage.callback import UsageCallbackHandler

# app.tools re-exports a list named copomis_tools, so the module is loaded explicitly.
copomis_tools = importlib.import_module("app.tools.copomis_tools")

HEAD = UserContext("sita", "Sita", (), client_id="bank-a", all_branches=True)
BRANCH = UserContext("ram", "Ram", ("014", "022"), client_id="bank-a")


def tool_config(ctx: UserContext | None) -> dict:
    """Build the tool ``config`` carrying ``user_context`` (empty when ``ctx`` is None)."""
    if ctx is None:
        return {"configurable": {}}
    return {
        "configurable": {
            "user_context": {
                "user_id": ctx.user_id,
                "full_name": ctx.full_name,
                "allowed_branches": list(ctx.allowed_branches),
                "client_id": ctx.client_id,
                "all_branches": ctx.all_branches,
            }
        }
    }


class UserContextTests(unittest.TestCase):
    """Branch-access rules of ``UserContext``."""

    def test_all_branch_user_may_query_any_branch(self) -> None:
        self.assertTrue(HEAD.has_access("999"))
        self.assertIsNone(HEAD.validate_branch(None))
        self.assertEqual(HEAD.validate_branch("014"), "014")
        self.assertIsNone(HEAD.get_branch_filter_codes(None))
        self.assertEqual(HEAD.get_branch_filter_codes("014"), ["014"])

    def test_branch_user_is_limited_to_their_rights(self) -> None:
        self.assertEqual(BRANCH.get_branch_filter_codes(None), ["014", "022"])
        self.assertEqual(BRANCH.get_branch_filter_codes("022"), ["022"])
        with self.assertRaises(PermissionError):
            BRANCH.get_branch_filter_codes("031")

    def test_single_branch_user_is_scoped_even_without_a_branch(self) -> None:
        self.assertEqual(UserContext("u", "U", ("014",)).get_branch_filter_codes(None), ["014"])

    def test_user_with_no_rights_gets_nothing(self) -> None:
        with self.assertRaises(PermissionError):
            UserContext("u", "U", ()).get_branch_filter_codes(None)


class DataSourceResolverTests(unittest.TestCase):
    """Client-to-database resolution by ``SingleDatabaseResolver``."""

    def setUp(self) -> None:
        self.database = object()
        self.resolver = SingleDatabaseResolver(
            lambda: self.database, parse_client_ids("Bank-A, bank-c")
        )

    def test_listed_clients_are_served_case_insensitively(self) -> None:
        self.assertIs(self.resolver.for_client("bank-a"), self.database)
        self.assertIs(self.resolver.for_client("BANK-C"), self.database)

    def test_other_clients_are_refused(self) -> None:
        with self.assertRaises(UnknownDataSourceError):
            self.resolver.for_client("bank-b")

    def test_sessions_without_a_client_keep_working(self) -> None:
        self.assertIs(self.resolver.for_client(""), self.database)

    def test_empty_configuration_serves_no_client(self) -> None:
        with self.assertRaises(UnknownDataSourceError):
            SingleDatabaseResolver(lambda: self.database, parse_client_ids("")).for_client("bank-a")


class ToolIsolationTests(unittest.TestCase):
    """Tools must be bound to the caller's tenant and branches and fail closed."""

    def setUp(self) -> None:
        self.resolver = MagicMock()
        self.service = MagicMock()
        self.service.get_metric_snapshot.return_value = [{"metric_value": 1}]
        for name, value in (
            ("get_data_source_resolver", lambda: self.resolver),
            ("CopomisDataService", MagicMock(return_value=self.service)),
        ):
            patcher = patch.object(copomis_tools, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, ctx, **args):
        """Invoke the ``get_metric_snapshot`` tool as ``ctx``."""
        args = {"metric_name": "Total Deposits", **args}
        return copomis_tools.get_metric_snapshot.invoke(args, config=tool_config(ctx))

    def test_without_a_user_context_nothing_runs(self) -> None:
        result = json.loads(self.call(None))
        self.assertIn("ACCESS_DENIED", result["error"])
        self.service.get_metric_snapshot.assert_not_called()

    def test_data_source_is_chosen_from_the_users_client(self) -> None:
        self.call(BRANCH)
        self.resolver.for_client.assert_called_once_with("bank-a")

    def test_client_without_a_data_source_is_denied(self) -> None:
        self.resolver.for_client.side_effect = UnknownDataSourceError("none for bank-z")
        result = json.loads(self.call(UserContext("u", "U", ("014",), client_id="bank-z")))
        self.assertIn("ACCESS_DENIED", result["error"])
        self.service.get_metric_snapshot.assert_not_called()

    def test_branch_user_query_is_filtered_to_their_branches(self) -> None:
        self.call(BRANCH)
        self.assertEqual(
            self.service.get_metric_snapshot.call_args.kwargs["branch_code"], ["014", "022"]
        )

    def test_branch_user_cannot_reach_another_branch(self) -> None:
        result = json.loads(self.call(BRANCH, branch_code="031"))
        self.assertIn("ACCESS_DENIED", result["error"])
        self.service.get_metric_snapshot.assert_not_called()

    def test_head_office_gets_no_branch_filter_or_a_chosen_one(self) -> None:
        self.call(HEAD)
        self.assertIsNone(self.service.get_metric_snapshot.call_args.kwargs["branch_code"])
        self.call(HEAD, branch_code="014")
        self.assertEqual(self.service.get_metric_snapshot.call_args.kwargs["branch_code"], ["014"])

    def test_metadata_tools_are_also_tenant_bound_and_fail_closed(self) -> None:
        denied = json.loads(copomis_tools.get_account_info.invoke({}, config=tool_config(None)))
        self.assertIn("ACCESS_DENIED", denied["error"])
        self.service.get_account_head_info.return_value = [{"head_code": "30.1"}]
        copomis_tools.get_account_info.invoke({}, config=tool_config(BRANCH))
        self.resolver.for_client.assert_called_with("bank-a")


class TurnConfigTests(unittest.TestCase):
    """Identity and scope carried by ``build_turn_config``."""

    def build(self, **kwargs):
        """Return the ``configurable`` dict for a fixed user."""
        return build_turn_config(
            "u1", "U One", ("014",), "conv-1", UsageCallbackHandler(), **kwargs
        )["configurable"]

    def test_memory_key_is_scoped_to_the_client(self) -> None:
        a = self.build(client_id="bank-a")
        b = self.build(client_id="bank-b")
        self.assertNotEqual(a["thread_id"], b["thread_id"])
        self.assertTrue(a["thread_id"].startswith("client_bank-a:user_u1:scope_"))
        self.assertTrue(a["thread_id"].endswith(":conv_conv-1"))

    def test_sessions_without_a_client_still_get_a_user_and_scope_scoped_key(self) -> None:
        thread_id = self.build()["thread_id"]
        self.assertTrue(thread_id.startswith("client_:user_u1:scope_"))
        self.assertNotEqual(thread_id, self.build(client_id="bank-a")["thread_id"])

    def test_user_context_carries_client_and_scope(self) -> None:
        ctx = self.build(client_id="bank-a", all_branches=True)["user_context"]
        self.assertEqual((ctx["client_id"], ctx["all_branches"]), ("bank-a", True))


class PromptContextTests(unittest.TestCase):
    """Branch context text given to the LLM."""

    def test_all_branch_user_is_told_so(self) -> None:
        text = format_branch_context(
            {"full_name": "Sita", "allowed_branches": [], "all_branches": True}
        )
        self.assertIn("ALL branches", text)
        self.assertNotIn("NONE", text)


if __name__ == "__main__":
    unittest.main()
