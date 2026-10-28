"""Tests for ``OutputValidator`` text validation and output sanitization.

Covers ``validate`` (non-empty text is valid; empty, whitespace and None are not) and
``sanitizeOutput`` (PII such as e-mail and phone is replaced by ``[REDACTED_*]`` markers and control
characters removed; empty input raises ``ValueError``).

Production module under test: ``app.validator.llm_output_validator`` (exported as
``app.validator.OutputValidator``).

Depends on:
    - ``app.validator``: ``OutputValidator``.

Used by:
    - pytest / ``unittest`` discovery.

Notes:
    - ``sanitizeOutput`` delegates to the LLM Guard gRPC client, which these tests replace with a
      mock, so no Guard server is needed. An unreachable Guard rejects the output (fail closed).
"""

import unittest
from unittest.mock import patch

from app.validator import OutputValidator


class TestOutputValidator(unittest.TestCase):
    """Test suite for OutputValidator class."""

    def setUp(self) -> None:
        self.validator = OutputValidator(fail_open=False)

    def test_validate_text_responses(self) -> None:
        self.assertTrue(self.validator.validate("Here is your revenue summary."))
        self.assertFalse(self.validator.validate(""))
        self.assertFalse(self.validator.validate("   \n\t  "))
        self.assertFalse(self.validator.validate(None))

    def test_sanitize_text_response_with_pii(self) -> None:
        raw_text = "User email is admin@enterprise.com and phone is 555-123-4567\x00."
        redacted = "User email is [REDACTED_EMAIL] and phone is [REDACTED_PHONE]."
        with patch("app.validator.llm_output_validator.AnalyticsGuardClient") as guard:
            guard.return_value.scan_output.return_value = (True, redacted, "")
            sanitized = self.validator.sanitizeOutput(raw_text)

        self.assertIn("[REDACTED_EMAIL]", sanitized)
        self.assertIn("[REDACTED_PHONE]", sanitized)
        self.assertNotIn("admin@enterprise.com", sanitized)
        self.assertNotIn("\x00", sanitized)

    def test_unreachable_guard_rejects_the_output_by_default(self) -> None:
        with patch("app.validator.llm_output_validator.AnalyticsGuardClient") as guard:
            guard.return_value.scan_output.side_effect = ConnectionError("guard down")
            with self.assertRaises(ValueError):
                self.validator.sanitizeOutput("Total deposits are Rs. 100.")

    def test_sanitize_invalid_format_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            self.validator.sanitizeOutput("")


if __name__ == "__main__":
    unittest.main()
