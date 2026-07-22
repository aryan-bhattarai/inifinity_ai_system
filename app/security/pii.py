import re
from typing import Dict, List
from app.security.models import PIIMatch


class PIIDetector:
    """Regex-based PII detector and redactor."""

    PATTERNS: Dict[str, re.Pattern] = {
        "EMAIL": re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"),
        "PHONE": re.compile(
            r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"
        ),
        "SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "CREDIT_CARD": re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
        "IPV4": re.compile(r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b"),
        "API_KEY": re.compile(
            r"\b(?:sk_[a-zA-Z0-9]{24,}|AIzaSy[a-zA-Z0-9_-]{33}|gsk_[a-zA-Z0-9]{48,})\b"
        ),
    }

    def detect(self, text: str) -> List[PIIMatch]:
        """Find all PII occurrences matching regex patterns."""
        matches: List[PIIMatch] = []
        if not text:
            return matches

        for entity_type, pattern in self.PATTERNS.items():
            for match in pattern.finditer(text):
                matches.append(
                    PIIMatch(
                        entity_type=entity_type,
                        value=match.group(0),
                        start_index=match.start(),
                        end_index=match.end(),
                    )
                )
        return matches

    def redact(self, text: str) -> str:
        """Replace all PII tokens with redacted placeholders."""
        if not text:
            return ""

        redacted_text = text
        for entity_type, pattern in self.PATTERNS.items():
            redacted_text = pattern.sub(f"[REDACTED_{entity_type}]", redacted_text)
        return redacted_text
