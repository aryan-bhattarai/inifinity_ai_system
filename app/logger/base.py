"""Abstract logging interface used across the application.

``Logger`` defines one abstract method, ``log(level, message, metadata)``, and concrete
convenience methods (``debug``, ``info``, ``warning``, ``error``, ``critical``) that delegate to
it. Components accept a ``Logger`` by dependency injection so the sink (console, file, JSON,
database) can be swapped without touching business logic.

Depends on:
    - No project modules (stdlib ``abc`` and ``typing`` only).

Used by:
    - ``app.logger.console``, ``app.logger.file``, ``app.logger.json``, ``app.logger.db``:
      implement it.
    - Services, auth, memory, security, usage and LLM modules: type their injected logger as
      ``Logger``.
    - ``tests/test_security.py``: uses it for test doubles.

Notes:
    - Callers must not pass secrets, credentials or raw user content in ``message`` or
      ``metadata``; see ``app.logger.redaction``.
"""

from abc import ABC, abstractmethod
from typing import Any


class Logger(ABC):
    """Abstract interface for enterprise logging implementations."""

    @abstractmethod
    def log(
        self,
        level: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Log a message with a given level and optional metadata."""

    def debug(self, message: str, metadata: dict[str, Any] | None = None) -> None:
        """Convenience method for DEBUG level logging."""
        self.log("DEBUG", message, metadata)

    def info(self, message: str, metadata: dict[str, Any] | None = None) -> None:
        """Convenience method for INFO level logging."""
        self.log("INFO", message, metadata)

    def warning(self, message: str, metadata: dict[str, Any] | None = None) -> None:
        """Convenience method for WARNING level logging."""
        self.log("WARNING", message, metadata)

    def error(self, message: str, metadata: dict[str, Any] | None = None) -> None:
        """Convenience method for ERROR level logging."""
        self.log("ERROR", message, metadata)

    def critical(self, message: str, metadata: dict[str, Any] | None = None) -> None:
        """Convenience method for CRITICAL level logging."""
        self.log("CRITICAL", message, metadata)
