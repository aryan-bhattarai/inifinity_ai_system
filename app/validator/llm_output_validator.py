"""Validation and guard-based sanitization of final LLM text output.

Part of the security layer: LLM output is never trusted. ``OutputValidator.validate`` rejects
non-string, empty or whitespace-only output. ``OutputValidator.sanitizeOutput`` first validates,
then sends the prompt and response to the LLM Guard gRPC server through
``AnalyticsGuardClient.scan_output``. If the Guard rejects the output a ``ValueError`` is raised;
otherwise the Guard's sanitized text is returned.

Depends on:
    - ``app.logger``: ``ConsoleLogger`` and ``Logger`` for injected logging.
    - ``app.security.guard_client``: ``AnalyticsGuardClient`` for the Guard scan.

Used by:
    - ``app.agent.nodes.output_sanitization_node``: sanitizes the final answer.
    - ``tests/test_output_validator.py``: unit tests.

Notes:
    - FAIL-CLOSED by default: if the Guard call raises (network error or timeout) the output is
      rejected with a ``ValueError`` and the user gets the security fallback. Only
      ``LLM_GUARD_FAIL_OPEN=true`` (or ``fail_open=True``) lets unscanned text through, after
      logging an error. An explicit Guard rejection always fails closed.
    - Only the error message and the rejection reason are logged, not the output text.
    - The PII detector and input sanitizer hooks are commented out and not active.
"""

from app.config import get_settings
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
        fail_open: bool | None = None,
    ) -> None:
        # self.pii_detector = pii_detector or PIIDetector()
        # self.sanitizer = sanitizer or InputSanitizer()
        """Create the validator.

        Args:
            logger: defaults to a console logger.
            fail_open: whether unscanned output may pass when the Guard is unreachable;
                ``None`` reads the ``LLM_GUARD_FAIL_OPEN`` setting (False by default).
        """
        self.logger = logger or ConsoleLogger(name="LLM_Output_Validator")
        self.fail_open = get_settings().LLM_GUARD_FAIL_OPEN if fail_open is None else fail_open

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
            if not self.fail_open:
                self.logger.error(
                    "Failed to scan output via LLM Guard (network error or timeout), failing closed.",
                    metadata={"error": str(e)},
                )
                raise ValueError("Output rejected: security scan unavailable") from e
            self.logger.error(
                "Failed to scan output via LLM Guard (network error or timeout), failing open.",
                metadata={"error": str(e)},
            )
            allowed, sanitized_text, reason = True, result, ""

        if not allowed:
            self.logger.warning("Output rejected by LLM Guard", metadata={"reason": reason})
            raise ValueError(f"Output rejected by LLM Guard: {reason}")

        self.logger.info(message="LLM output sanitized by LLM Guard.")
        return sanitized_text
