from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class Logger(ABC):
    """Abstract interface for enterprise logging implementations."""

    @abstractmethod
    def log(
        self,
        level: str,
        message: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Log a message with a given level and optional metadata."""
        pass

    def debug(self, message: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Convenience method for DEBUG level logging."""
        self.log("DEBUG", message, metadata)

    def info(self, message: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Convenience method for INFO level logging."""
        self.log("INFO", message, metadata)

    def warning(self, message: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Convenience method for WARNING level logging."""
        self.log("WARNING", message, metadata)

    def error(self, message: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Convenience method for ERROR level logging."""
        self.log("ERROR", message, metadata)

    def critical(self, message: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Convenience method for CRITICAL level logging."""
        self.log("CRITICAL", message, metadata)
