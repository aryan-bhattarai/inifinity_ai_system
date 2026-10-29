"""Data types shared across the security package.

Security layer. Defines ``SecurityViolationException`` (raised on a rejected input),
``PIIMatch`` (one detected PII entity with offsets), ``SanitizedInput`` (frozen result of
the input pipeline: raw text, sanitised text, PII matches and an injection flag) and
``ViolationType`` (input vs output violation markers). No logic, no I/O.

Depends on:

Used by:
    - ``app.security.pipeline``, ``app.security.pii``: produce and consume these types.
    - ``app.agent.nodes.security_node``, ``security_fallback_node``,
      ``output_sanitization_node``: use the exception and ``ViolationType``.
    - ``tests.test_conversation_log``, ``tests.test_login_throttle_and_guard``: import them.
"""

from dataclasses import dataclass, field
from enum import Enum


class SecurityViolationException(Exception):
    """Raised when a security threat (e.g. prompt injection) is detected."""


@dataclass(frozen=True)
class PIIMatch:
    """Represents a single detected PII entity."""

    entity_type: str
    value: str
    start_index: int
    end_index: int


@dataclass(frozen=True)
class SanitizedInput:
    """Data Transfer Object containing the processed input state."""

    raw_input: str
    sanitized_input: str
    pii_matches: list[PIIMatch] = field(default_factory=list)
    is_injection_detected: bool = False


class ViolationType(str, Enum):
    """Marker values telling whether a violation came from the input or the output."""

    INPUT_VIOLATION = "input_violation"
    OUTPUT_VIOLATION = "output_violation"
