"""Local input sanitiser and injection pattern detector.

Security layer. ``InputSanitizer.sanitize`` strips null bytes and control characters
(keeping newline and tab) and trims whitespace. ``detectInjection`` reports whether text
matches known prompt-injection or SQL-command patterns. It is a cheap local heuristic,
not a full defence.

Depends on:

Used by:
    - ``app.security``: re-exported as ``InputSanitizer``.
    - No other active importers (the validator references it only in a comment).

Notes:
    - The last pattern flags any ``;``, ``--`` or comment marker, so it is deliberately strict.
"""

import re


class InputSanitizer:
    """Sanitizes control codes and detects prompt/SQL injection attacks."""

    INJECTION_PATTERNS = [
        re.compile(r"(?i)\b(ignore|disregard|forget)\s+previous\s+instructions\b"),
        re.compile(r"(?i)\b(system\s+prompt|developer\s+mode|jailbreak)\b"),
        re.compile(
            r"(?i)\b(exec|execute|drop\s+table|delete\s+from|insert\s+into|union\s+select)\b"
        ),
        re.compile(r"(--|/\*|\*/|;)"),
    ]

    def sanitize(self, text: str) -> str:
        """Strip control characters, null bytes, and trim whitespace."""
        if not text:
            return ""
        # Remove null bytes and non-printable control characters (except newline/tab)
        cleaned = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", text)
        return cleaned.strip()

    def detectInjection(self, text: str) -> bool:
        """Return True if prompt injection or SQL command payload is detected."""
        if not text:
            return False
        return any(pattern.search(text) for pattern in self.INJECTION_PATTERNS)
