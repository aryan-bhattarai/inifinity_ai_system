import unittest
from typing import Optional
from pydantic import BaseModel, Field
from app.validator.schema import SchemaValidator, SchemaValidationException

class MockDashboardBulkToolSchema(BaseModel):
    currentPageNumber: int = Field(..., gt=0)
    recordsPerPage: int = Field(..., gt=0, le=100)
    isCountData: int = Field(..., ge=0, le=1)

class TestSchemaValidator(unittest.TestCase):
    def test_valid_payload(self) -> None:
        payload = {
            "currentPageNumber": 1,
            "recordsPerPage": 10,
            "isCountData": 1
        }
        # Should not raise any exceptions
        result = SchemaValidator.validate_tool_input(payload, MockDashboardBulkToolSchema)
        self.assertIsInstance(result, MockDashboardBulkToolSchema)
        self.assertEqual(result.currentPageNumber, 1)

    def test_invalid_payload_raises_exception(self) -> None:
        # isCountData must be 0 or 1, recordsPerPage must be <= 100
        payload = {
            "currentPageNumber": 0,  # Invalid: must be > 0
            "recordsPerPage": 500,   # Invalid: must be <= 100
            "isCountData": 2         # Invalid: must be 0 or 1
        }
        with self.assertRaises(SchemaValidationException) as context:
            SchemaValidator.validate_tool_input(payload, MockDashboardBulkToolSchema)
        
        err_msg = str(context.exception)
        self.assertIn("Tool input validation failed", err_msg)
        self.assertIn("Field 'currentPageNumber'", err_msg)
        self.assertIn("Field 'recordsPerPage'", err_msg)
        self.assertIn("Field 'isCountData'", err_msg)

if __name__ == "__main__":
    unittest.main()
