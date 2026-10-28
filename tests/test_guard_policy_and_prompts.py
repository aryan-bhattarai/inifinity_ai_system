"""Tests for the LLM Guard failure policy (fail closed by default) and the executor prompts.

Covers: the ``LLM_GUARD_FAIL_OPEN`` setting defaults to False; ``OutputValidator`` and
``SecurityPipeline`` reject text when the Guard is unreachable unless fail-open is chosen
explicitly; an explicit Guard rejection fails closed in both modes; and every executor prompt
carries the branch access rules with no unsubstituted ``{BRANCH_CONTEXT_RULES}`` placeholder.

Production modules under test: ``app.validator.llm_output_validator``, ``app.security.pipeline``,
``app.config`` and the ``app.prompts`` builders.

Depends on:
    - ``unittest.mock``: replaces the gRPC ``AnalyticsGuardClient`` so no server is contacted.

Used by:
    - pytest / ``unittest`` discovery.
"""

import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from app.config import Settings
from app.prompts.anomaly_prompt import get_anomaly_prompt
from app.prompts.balance_prompt import get_balance_prompt
from app.prompts.comparison_prompt import get_comparison_prompt
from app.prompts.ratio_prompt import get_ratio_prompt
from app.prompts.report_orchestrator_prompt import get_report_orchestrator_prompt
from app.prompts.schema_context import BRANCH_CONTEXT_RULES, EXECUTOR_BASE_RULES
from app.prompts.trend_prompt import get_trend_prompt
from app.prompts.validation_prompt import get_validation_prompt
from app.security.models import SecurityViolationException
from app.security.pipeline import SecurityPipeline
from app.validator.llm_output_validator import OutputValidator

PLACEHOLDER = "{BRANCH_CONTEXT_RULES}"


@contextmanager
def guard_stub(*, raises: bool):
    """Replaces the gRPC client: it either fails to connect or explicitly rejects the text."""
    with patch("app.validator.llm_output_validator.AnalyticsGuardClient") as guard:
        if raises:
            guard.return_value.scan_output.side_effect = ConnectionError("guard down")
        else:
            guard.return_value.scan_output.return_value = (False, "", "unsafe")
        yield guard


class GuardPolicyTests(unittest.TestCase):
    def test_setting_defaults_to_fail_closed(self) -> None:
        self.assertFalse(Settings(_env_file=None, LANGCHAIN_PROJECT="t").LLM_GUARD_FAIL_OPEN)

    def test_output_is_rejected_when_the_guard_is_down(self) -> None:
        validator = OutputValidator(logger=MagicMock(), fail_open=False)
        with guard_stub(raises=True), self.assertRaises(ValueError):
            validator.sanitizeOutput("Total deposits are 100.")

    def test_output_passes_only_when_fail_open_is_chosen(self) -> None:
        validator = OutputValidator(logger=MagicMock(), fail_open=True)
        with guard_stub(raises=True):
            self.assertEqual(
                validator.sanitizeOutput("Total deposits are 100."), "Total deposits are 100."
            )

    def test_output_policy_comes_from_the_setting_by_default(self) -> None:
        validator = OutputValidator(logger=MagicMock())
        self.assertFalse(validator.fail_open)
        with guard_stub(raises=True), self.assertRaises(ValueError):
            validator.sanitizeOutput("anything")

    def test_an_explicit_guard_rejection_fails_closed_in_both_modes(self) -> None:
        for fail_open in (False, True):
            validator = OutputValidator(logger=MagicMock(), fail_open=fail_open)
            with (
                guard_stub(raises=False),
                self.assertRaises(ValueError, msg=f"fail_open={fail_open}"),
            ):
                validator.sanitizeOutput("unsafe text")

    def test_input_pipeline_follows_the_same_default(self) -> None:
        with patch("app.security.pipeline.AnalyticsGuardClient") as guard:
            guard.return_value.scan_input.side_effect = ConnectionError("guard down")
            pipeline = SecurityPipeline(logger=MagicMock())
            self.assertFalse(pipeline.fail_open)
            with self.assertRaises(SecurityViolationException):
                pipeline.process("hello")


class ExecutorPromptTests(unittest.TestCase):
    BUILDERS = (
        get_anomaly_prompt,
        get_balance_prompt,
        get_comparison_prompt,
        get_ratio_prompt,
        get_report_orchestrator_prompt,
        get_trend_prompt,
        get_validation_prompt,
    )

    def test_shared_rules_embed_the_branch_rules(self) -> None:
        self.assertIn(BRANCH_CONTEXT_RULES, EXECUTOR_BASE_RULES)
        self.assertNotIn(PLACEHOLDER, EXECUTOR_BASE_RULES)

    def test_every_executor_prompt_carries_the_branch_rules(self) -> None:
        for build in self.BUILDERS:
            prompt = build()
            self.assertNotIn(PLACEHOLDER, prompt, build.__name__)
            self.assertIn("BRANCH ACCESS RULES", prompt, build.__name__)


if __name__ == "__main__":
    unittest.main()
