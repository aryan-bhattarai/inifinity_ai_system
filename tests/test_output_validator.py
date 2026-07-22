import unittest
from app.validator import OutputValidator, QueryResult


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

    def test_validate_query_result(self) -> None:
        valid_res = QueryResult(
            columns=["id", "name"],
            rows=[[1, "Alice"], [2, "Bob"]],
            row_count=2,
            execution_time_ms=12.5,
        )
        self.assertTrue(self.validator.validate(valid_res))

        invalid_res = QueryResult(
            columns="not_a_list",
            rows=[[1, "Alice"]],
            row_count=1,
        )
        self.assertFalse(self.validator.validate(invalid_res))

    def test_sanitize_query_result_redacts_cell_pii(self) -> None:
        res = QueryResult(
            columns=["id", "email", "amount"],
            rows=[
                [1, "john@company.com", 1500.50],
                [2, "sarah@company.com", 2400.00],
            ],
            row_count=2,
            execution_time_ms=5.0,
        )

        sanitized_res = self.validator.sanitizeOutput(res)
        self.assertEqual(sanitized_res.row_count, 2)
        self.assertEqual(sanitized_res.columns, ["id", "email", "amount"])

        # Row 1 check
        self.assertEqual(sanitized_res.rows[0][0], 1)
        self.assertEqual(sanitized_res.rows[0][1], "[REDACTED_EMAIL]")
        self.assertEqual(sanitized_res.rows[0][2], 1500.50)

        # Row 2 check
        self.assertEqual(sanitized_res.rows[1][0], 2)
        self.assertEqual(sanitized_res.rows[1][1], "[REDACTED_EMAIL]")
        self.assertEqual(sanitized_res.rows[1][2], 2400.00)

    def test_sanitize_invalid_format_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            self.validator.sanitizeOutput("")


if __name__ == "__main__":
    unittest.main()
