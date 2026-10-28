"""Input security pipeline backed by the remote LLM Guard server.

Security layer. ``SecurityPipeline.process`` sends the raw user input to LLM Guard through
``AnalyticsGuardClient`` and returns a ``SanitizedInput``. If the guard rejects the input a
``SecurityViolationException`` is raised. If the guard is unreachable or times out the
outcome depends on ``fail_open`` (default from the ``LLM_GUARD_FAIL_OPEN`` setting, which
is False): when False it raises a violation (fail closed), when True it logs an error and
lets the raw input through. Inputs are logged only as descriptors via ``describe_text``, never as raw
text.

Depends on:
    - ``app.config``: ``LLM_GUARD_FAIL_OPEN`` default.
    - ``app.logger``: ``Logger``, ``ConsoleLogger`` and the ``describe_text`` redaction helper.
    - ``app.security.guard_client``: the gRPC client.
    - ``app.security.models``: ``SanitizedInput``, ``SecurityViolationException``.

Used by:
    - ``app.agent.nodes.security_node``: runs every user query through it.
    - ``app.security``: re-exported; ``tests.test_login_throttle_and_guard`` and
      ``tests.test_memory_isolation`` use it.

Notes:
    - Creating a pipeline instantiates the singleton ``AnalyticsGuardClient`` (reads the TLS
      certificate and opens a channel).
"""

from app.config import get_settings
from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.logger.redaction import describe_text
from app.security.guard_client import AnalyticsGuardClient
from app.security.models import SanitizedInput, SecurityViolationException


class SecurityPipeline:
    """Pipeline coordinating InputSanitizer and PIIDetector."""

    def __init__(
        self,
        # input_sanitizer: Optional[InputSanitizer] = None,
        # pii_detector: Optional[PIIDetector] = None,
        logger: Logger | None = None,
        fail_open: bool | None = None,
    ) -> None:
        """Create the pipeline; ``fail_open=None`` reads the ``LLM_GUARD_FAIL_OPEN`` setting."""
        # self.input_sanitizer = input_sanitizer or InputSanitizer()
        # self.pii_detector = pii_detector or PIIDetector()
        self.logger = logger or ConsoleLogger(name="SECURITY_PIPELINE")
        self.guard_client = AnalyticsGuardClient()
        self.fail_open = get_settings().LLM_GUARD_FAIL_OPEN if fail_open is None else fail_open

    def process(self, raw_input: str) -> SanitizedInput:
        """Process raw user input through the remote LLM-Guard gRPC Server.

        Raises:
            SecurityViolationException: input rejected, or scan unavailable when failing closed.
        """

        try:
            allowed, sanitized_text, reason = self.guard_client.scan_input(raw_input)
        except Exception as e:
            if not self.fail_open:
                self.logger.error(
                    "Failed to scan input via LLM Guard (network error or timeout), failing closed.",
                    metadata={"error": str(e)},
                )
                raise SecurityViolationException("Input rejected: security scan unavailable")
            self.logger.error(
                "Failed to scan input via LLM Guard (network error or timeout), failing open.",
                metadata={"error": str(e)},
            )
            allowed, sanitized_text, reason = True, raw_input, ""

        if not allowed:
            self.logger.warning(
                message="Security threat detected by LLM Guard",
                metadata={"input": describe_text(raw_input), "reason": reason},
            )
            raise SecurityViolationException(f"Input rejected by LLM Guard: {reason}")

        self.logger.info(
            "Raw input successfully sanitized by LLM Guard",
            metadata={
                "input": describe_text(raw_input),
                "sanitized": describe_text(sanitized_text),
            },
        )

        return SanitizedInput(
            raw_input=raw_input,
            sanitized_input=sanitized_text,
            # pii_matches=[],  # Deprecated local field
            # is_injection_detected=False,
        )
