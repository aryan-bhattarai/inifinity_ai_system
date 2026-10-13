from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.security.guard_client import AnalyticsGuardClient
from app.security.models import SanitizedInput, SecurityViolationException


class SecurityPipeline:
    """Pipeline coordinating InputSanitizer and PIIDetector."""

    def __init__(
        self,
        # input_sanitizer: Optional[InputSanitizer] = None,
        # pii_detector: Optional[PIIDetector] = None,
        logger: Logger | None = None,
    ) -> None:
        # self.input_sanitizer = input_sanitizer or InputSanitizer()
        # self.pii_detector = pii_detector or PIIDetector()
        self.logger = logger or ConsoleLogger(name="SECURITY_PIPELINE")
        self.guard_client = AnalyticsGuardClient()

    def process(self, raw_input: str) -> SanitizedInput:
        """Process raw user input through the remote LLM-Guard gRPC Server."""

        try:
            allowed, sanitized_text, reason = self.guard_client.scan_input(raw_input)
        except Exception as e:
            self.logger.error(
                "Failed to scan input via LLM Guard (network error or timeout), failing open.",
                metadata={"error": str(e)},
            )
            allowed, sanitized_text, reason = True, raw_input, ""

        if not allowed:
            self.logger.warning(
                message="Security threat detected by LLM Guard",
                metadata={"raw_input": raw_input, "reason": reason},
            )
            raise SecurityViolationException(f"Input rejected by LLM Guard: {reason}")

        self.logger.info(
            "Raw input successfully sanitized by LLM Guard",
            metadata={"raw_input": raw_input, "sanitized_text": sanitized_text},
        )

        return SanitizedInput(
            raw_input=raw_input,
            sanitized_input=sanitized_text,
            # pii_matches=[],  # Deprecated local field
            # is_injection_detected=False,
        )
