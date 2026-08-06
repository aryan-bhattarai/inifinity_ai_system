from typing import Optional
from app.security.pii import PIIDetector
from app.security.sanitizer import InputSanitizer
from app.logger import Logger, ConsoleLogger

class OutputValidator:
    """Validator for LLM text responses and SQL query results."""

    def __init__(
        self,
        pii_detector: Optional[PIIDetector] = None,
        sanitizer: Optional[InputSanitizer] = None,
        logger: Optional[Logger] = None
    ) -> None:
        self.pii_detector = pii_detector or PIIDetector()
        self.sanitizer = sanitizer or InputSanitizer()
        self.logger = logger or ConsoleLogger(name="LLM_Output_Validator")

    def validate(self, result: str) -> bool:
        """Check if final LLM textual output is valid and non-empty."""
        if not result or not isinstance(result, str):
            self.logger.debug(message="Invalid LLM output.")
            return False
        return len(result.strip()) > 0

    def sanitizeOutput(self, result: str) -> str:
        """Sanitize control characters and redact PII from the final LLM text output."""
        if not self.validate(result):
            self.logger.debug(message="Invalid LLM output.")
            raise ValueError("Invalid output format cannot be sanitized")

        cleaned = self.sanitizer.sanitize(result)
        self.logger.info(message="LLM output sanitized.")
        return self.pii_detector.redact(cleaned)
