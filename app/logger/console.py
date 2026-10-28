"""Console logger that writes ANSI-colored records to stdout.

``ConsoleLogger`` wraps a standard ``logging.Logger`` (one stdout handler is attached per logger
name, level DEBUG) and renders ``[time] [LEVEL] [name]: message | metadata=...``.
``ColoredFormatter`` adds the colored level badge. It is the default logger when none is
injected. Unknown level names fall back to INFO. Metadata is rendered with ``repr`` as given, so
it must already be free of secrets.

Depends on:
    - ``app.logger.base``: ``Logger`` interface.

Used by:
    - Most modules (agent nodes, API, auth, services, memory, security, llm, usage, validator,
      plotting): default logger via ``from app.logger.console import ConsoleLogger``.

Notes:
    - Handlers are attached only once per logger name, so repeated construction does not
      duplicate output.
"""

import logging
import sys
from typing import Any

from app.logger.base import Logger


class ColoredFormatter(logging.Formatter):
    """Custom logging formatter rendering ANSI colored level badges.
    Formats the record in [%(asctime)s] [%(loglevel)s] [%(name)s]: %(message)s
    """

    RESET = "\033[0m"
    COLORS = {
        "DEBUG": "\033[36m",  # Cyan
        "INFO": "\033[32m",  # Green
        "WARNING": "\033[33m",  # Yellow
        "ERROR": "\033[31m",  # Red
        "CRITICAL": "\033[35m",  # Magenta
    }

    def format(self, record: logging.LogRecord) -> str:
        """Add a colored ``loglevel`` field to the record and format it."""
        color = self.COLORS.get(record.levelname, self.RESET)
        record.loglevel = f"{color}{record.levelname}{self.RESET}"
        return super().format(record)


class ConsoleLogger(Logger):
    """Console logger implementation with ANSI color support."""

    def __init__(self, name: str = "console_logger") -> None:
        self.logger = logging.getLogger(name)
        if not self.logger.handlers:
            handler = logging.StreamHandler(sys.stdout)
            formatter = ColoredFormatter(
                "[%(asctime)s] [%(loglevel)s] [%(name)s]: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
            handler.setFormatter(formatter)
            self.logger.addHandler(handler)
            self.logger.setLevel(logging.DEBUG)

    def log(
        self,
        level: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Emit ``message`` (with ``metadata`` appended when present) at ``level``."""
        log_level = getattr(logging, level.upper(), logging.INFO)
        extra_info = f" | metadata={metadata}" if metadata else ""
        self.logger.log(log_level, f"{message}{extra_info}")
