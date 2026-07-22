from typing import Any, Optional
from app.security.pii import PIIDetector
from app.security.sanitizer import InputSanitizer
from app.validator.models import QueryResult


class OutputValidator:
    """Validator for LLM text responses and SQL query results."""

    def __init__(
        self,
        pii_detector: Optional[PIIDetector] = None,
        sanitizer: Optional[InputSanitizer] = None,
    ) -> None:
        self.pii_detector = pii_detector or PIIDetector()
        self.sanitizer = sanitizer or InputSanitizer()

    def validate(self, result: Any) -> bool:
        """Check if output is valid (text is non-empty; QueryResult has correct structure)."""
        if result is None:
            return False

        if isinstance(result, str):
            return len(result.strip()) > 0

        if isinstance(result, QueryResult):
            return (
                isinstance(result.columns, list)
                and isinstance(result.rows, list)
                and result.row_count >= 0
            )

        return False

    def sanitizeOutput(self, result: Any) -> Any:
        """Sanitize control characters and redact PII from text or QueryResult."""
        if not self.validate(result):
            raise ValueError("Invalid output format cannot be sanitized")

        if isinstance(result, str):
            cleaned = self.sanitizer.sanitize(result)
            return self.pii_detector.redact(cleaned)

        if isinstance(result, QueryResult):
            sanitized_rows = []
            for row in result.rows:
                sanitized_row = [
                    self.pii_detector.redact(self.sanitizer.sanitize(cell))
                    if isinstance(cell, str)
                    else cell
                    for cell in row
                ]
                sanitized_rows.append(sanitized_row)

            return QueryResult(
                columns=result.columns,
                rows=sanitized_rows,
                row_count=len(sanitized_rows),
                execution_time_ms=result.execution_time_ms,
            )

        return result
