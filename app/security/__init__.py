"""Public API of the security package.

Security layer. Re-exports the input sanitiser, PII detector, security pipeline and the
shared models: ``InputSanitizer`` (local control-character and injection pattern checks),
``PIIDetector`` (regex PII detection and redaction), ``SecurityPipeline`` (remote LLM
Guard scan), ``PIIMatch``, ``SanitizedInput``, ``SecurityViolationException`` and
``ViolationType``. ``guard_client`` holds the gRPC client and ``generated`` the protoc
output.

Depends on:
    - ``app.security.models``, ``app.security.pii``, ``app.security.pipeline``,
      ``app.security.sanitizer``: the re-exported names.

Used by:
    - ``tests.test_security``: imports the public names from the package.
"""

from app.security.models import (
    PIIMatch,
    SanitizedInput,
    SecurityViolationException,
    ViolationType,
)
from app.security.pii import PIIDetector
from app.security.pipeline import SecurityPipeline
from app.security.sanitizer import InputSanitizer

__all__ = [
    "InputSanitizer",
    "PIIDetector",
    "PIIMatch",
    "SanitizedInput",
    "SecurityPipeline",
    "SecurityViolationException",
    "ViolationType",
]
