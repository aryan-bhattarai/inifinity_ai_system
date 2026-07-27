import unittest
from app.validator import OutputValidator


class TestOutputValidator(unittest.TestCase):
    """Test suite for OutputValidator class."""

    def setUp(self) -> None:
        self.validator = OutputValidator()

    def test_validate_text_responses(self) -> None:
        self.assertTrue(self.validator.validate("Here is your revenue summary."))
        self.assertFalse(self.validator.validate(""))
        self.assertFalse(self.validator.validate("   \n\t  "))
        self.assertFalse(self.validator.validate(None))

    def test_sanitize_text_response_with_pii(self) -> None:
        raw_text = "User email is admin@enterprise.com and phone is 555-123-4567\x00."
        sanitized = self.validator.sanitizeOutput(raw_text)

        self.assertIn("[REDACTED_EMAIL]", sanitized)
        self.assertIn("[REDACTED_PHONE]", sanitized)
        self.assertNotIn("admin@enterprise.com", sanitized)
        self.assertNotIn("\x00", sanitized)



    def test_sanitize_invalid_format_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            self.validator.sanitizeOutput("")


if __name__ == "__main__":
    unittest.main()
