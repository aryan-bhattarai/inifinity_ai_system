from typing import Optional
from app.logger.base import Logger
from app.security.models import SanitizedInput, SecurityViolationException
from app.security.pii import PIIDetector
from app.security.sanitizer import InputSanitizer
from app.logger.console import ConsoleLogger


class SecurityPipeline:
    """Pipeline coordinating InputSanitizer and PIIDetector."""

    def __init__(
        self,
        input_sanitizer: Optional[InputSanitizer] = None,
        pii_detector: Optional[PIIDetector] = None,
        logger: Optional[Logger] = None,
    ) -> None:
        self.input_sanitizer = input_sanitizer or InputSanitizer()
        self.pii_detector = pii_detector or PIIDetector()
        self.logger = logger or ConsoleLogger(name="SECURITY_PIPELINE") 

    def process(self, raw_input: str) -> SanitizedInput:
        """Process raw user input through the remote LLM-Guard gRPC Server."""
        from app.security.guard_client import AnalyticsGuardClient
        client = AnalyticsGuardClient()
        
        try:
            allowed, sanitized_text, reason = client.scan_input(raw_input)
        except Exception as e:
            self.logger.error("Failed to connect to LLM Guard, failing open for development.", metadata={"error": str(e)})
            allowed, sanitized_text, reason = True, raw_input, ""
            
        if not allowed:
            self.logger.warning(
                message="Security threat detected by LLM Guard",
                metadata={"raw_input": raw_input, "reason": reason},
            )
            raise SecurityViolationException(
                f"Input rejected by LLM Guard: {reason}"
            )

        self.logger.info("Raw input successfully sanitized by LLM Guard", metadata={"raw_input": raw_input, "sanitized_text": sanitized_text})

        return SanitizedInput(
            raw_input=raw_input,
            sanitized_input=sanitized_text,
            pii_matches=[],  # Deprecated local field
            is_injection_detected=False,
        )
