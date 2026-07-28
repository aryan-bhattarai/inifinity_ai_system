from typing import Optional
from app.security.pii import PIIDetector
from app.security.sanitizer import InputSanitizer


class OutputValidator:
    """Validator for LLM text responses and SQL query results."""

    def __init__(
        self,
        pii_detector: Optional[PIIDetector] = None,
        sanitizer: Optional[InputSanitizer] = None,
    ) -> None:
        self.pii_detector = pii_detector or PIIDetector()
        self.sanitizer = sanitizer or InputSanitizer()

    def validate(self, result: str) -> bool:
        """Check if final LLM textual output is valid and non-empty."""
        if not result or not isinstance(result, str):
            return False
        return len(result.strip()) > 0

    def sanitizeOutput(self, result: str) -> str:
        """Sanitize control characters and redact PII from the final LLM text output."""
        if not self.validate(result):
            raise ValueError("Invalid output format cannot be sanitized")

        cleaned = self.sanitizer.sanitize(result)
        return self.pii_detector.redact(cleaned)
