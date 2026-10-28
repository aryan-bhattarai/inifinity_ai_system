"""File logger writing formatted plain-text records.

``FileLogger`` appends ``[time] [LEVEL] [name]: message | metadata=...`` lines to a UTF-8 file
(default ``logs/app.log``) using a standard ``logging.FileHandler``. The parent directory is
created on construction and a handler is attached only once per file path. Unknown level names
fall back to INFO.

Depends on:
    - ``app.logger.base``: ``Logger`` interface.

Used by:
    - ``app.logger`` package re-export only; no other importers.

Notes:
    - Metadata is written as given and must already be free of secrets and personal data.
    - The ``%(name)s`` field in the format is the internal logger name
      (``file_logger_<path>``), not the ``name`` argument.
"""

import logging
from pathlib import Path
from typing import Any

from app.logger.base import Logger


class FileLogger(Logger):
    """File logger implementation writing formatted plain-text log records."""

    def __init__(self, name: str, file_path: str = "logs/app.log") -> None:
        """Open (creating directories as needed) the log file at ``file_path``."""
        self._file_path = file_path
        self.name = name
        self.logger = logging.getLogger(f"file_logger_{file_path}")
        if not self.logger.handlers:
            Path(file_path).parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(file_path, encoding="utf-8")
            formatter = logging.Formatter(
                "[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
            handler.setFormatter(formatter)
            self.logger.addHandler(handler)
            self.logger.setLevel(logging.DEBUG)

    @property
    def file_path(self) -> str:
        """Returns target file path."""
        return self._file_path

    def log(
        self,
        level: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Write ``message`` (with ``metadata`` appended when present) at ``level``."""
        log_level = getattr(logging, level.upper(), logging.INFO)
        extra_info = f" | metadata={metadata}" if metadata else ""
        self.logger.log(log_level, f"{message}{extra_info}")
