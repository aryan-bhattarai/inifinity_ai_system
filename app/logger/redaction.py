"""Helpers that keep sensitive values out of log lines.

``fingerprint`` returns a short SHA-256 prefix (12 hex chars) so log entries can be correlated
without revealing the value. ``describe_text`` returns only the length and fingerprint of user
text, never the content. Use these instead of logging raw prompts, identifiers or answers.

Depends on:
    - No project modules (stdlib ``hashlib`` only).

Used by:
    - ``app.memory.redis_memory``: ``fingerprint`` to log identifiers safely.
    - ``app.security.pipeline``: ``describe_text`` to log user input safely.
    - ``tests/test_memory_isolation.py``: checks the helpers.

Notes:
    - The hash is unsalted and truncated; it is for correlation, not for anonymization of
      low-entropy values.
"""

import hashlib

DIGEST_CHARS = 12


def fingerprint(value: str) -> str:
    """Short hash that lets log lines be correlated without revealing the value."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:DIGEST_CHARS]


def describe_text(text: str) -> dict[str, object]:
    """Log-safe description of user text: its size and a hash, never the content."""
    return {"chars": len(text), "sha256": fingerprint(text)}
