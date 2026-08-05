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
        """Process raw user input through injection check, sanitization, and PII redaction."""
        if self.input_sanitizer.detectInjection(raw_input):
            if self.logger:
                self.logger.warning(
                    message="Security threat detected: Prompt injection attempt",
                    metadata={"raw_input": raw_input},
                )
            voilatation_data = SanitizedInput(raw_input=raw_input, is_injection_detected=True)

            self.logger.critical("Injection detected", metadata={"raw_input": voilatation_data.raw_input, "is_injection_detected": voilatation_data.is_injection_detected})

            raise SecurityViolationException(
                f"Injection detected in raw input: {voilatation_data.raw_input}"
            )

        sanitized_text = self.input_sanitizer.sanitize(raw_input)
        pii_matches = self.pii_detector.detect(sanitized_text)
        redacted_text = self.pii_detector.redact(sanitized_text)

        self.logger.info("Raw input successfully sanitized", metadata={"raw_input": raw_input, "sanitized_text": redacted_text})

        return SanitizedInput(
            raw_input=raw_input,
            sanitized_input=redacted_text,
            pii_matches=pii_matches,
            is_injection_detected=False,
        )
