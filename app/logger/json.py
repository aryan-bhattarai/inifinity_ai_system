"""JSON-lines logger for structured, machine-readable logs.

``JSONLogger`` appends one JSON object per call to a file (default ``logs/app.json.log``) with
UTC ISO timestamp, upper-cased level, logger name, message and metadata (empty dict when none).
The parent directory is created on construction. The file is opened in append mode for each
record, so no handle is kept open.

Depends on:
    - ``app.logger.base``: ``Logger`` interface.

Used by:
    - ``app.logger`` package re-export only; no other importers.

Notes:
    - ``json.dumps`` raises ``TypeError`` for non-serializable metadata values.
    - Metadata is written as given and must already be free of secrets and personal data.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.logger.base import Logger


class JSONLogger(Logger):
    """JSON logger implementation emitting structured JSON lines."""

    def __init__(self, name: str, file_path: str = "logs/app.json.log") -> None:
        """Remember ``name`` and ``file_path`` and ensure the log directory exists."""
        self._file_path = file_path
        self.name = name
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)

    @property
    def file_path(self) -> str:
        """Returns target JSON log file path."""
        return self._file_path

    def log(
        self,
        level: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Append one JSON line with timestamp, level, name, message and metadata."""
        log_entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": level.upper(),
            "name": self.name,
            "message": message,
            "metadata": metadata or {},
        }
        with open(self._file_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_entry) + "\n")
