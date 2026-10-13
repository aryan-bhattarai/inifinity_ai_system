from app.logger import ConsoleLogger, Logger
from app.security.guard_client import AnalyticsGuardClient

# from app.security.pii import PIIDetector
# from app.security.sanitizer import InputSanitizer


class OutputValidator:
    """Validator for LLM text responses and SQL query results."""

    def __init__(
        self,
        # pii_detector: PIIDetector | None = None,
        # sanitizer: InputSanitizer | None = None,
        logger: Logger | None = None,
    ) -> None:
        # self.pii_detector = pii_detector or PIIDetector()
        # self.sanitizer = sanitizer or InputSanitizer()
        self.logger = logger or ConsoleLogger(name="LLM_Output_Validator")

    def validate(self, result: str) -> bool:
        """Check if final LLM textual output is valid and non-empty."""
        if not result or not isinstance(result, str):
            self.logger.debug(message="Invalid LLM output.")
            return False
        return len(result.strip()) > 0

    def sanitizeOutput(self, result: str, prompt: str = "") -> str:
        """Sanitize output and check factual consistency using LLM Guard gRPC Server."""
        if not self.validate(result):
            raise ValueError("Invalid output format cannot be sanitized")

        client = AnalyticsGuardClient()

        try:
            allowed, sanitized_text, reason = client.scan_output(prompt, result)
        except Exception as e:
            self.logger.error(
                "Failed to scan output via LLM Guard (network error or timeout), failing open.",
                metadata={"error": str(e)},
            )
            allowed, sanitized_text, reason = True, result, ""

        if not allowed:
            self.logger.warning(
                "Output rejected by LLM Guard", metadata={"reason": reason}
            )
            raise ValueError(f"Output rejected by LLM Guard: {reason}")

        self.logger.info(message="LLM output sanitized by LLM Guard.")
        return sanitized_text
