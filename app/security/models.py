from dataclasses import dataclass, field
from enum import auto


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


class ViolationType:
    INPUT_VIOLATION = auto()
    OUTPUT_VIOLATION = auto()
