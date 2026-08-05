import logging
import sys
from typing import Any, Dict, Optional
from app.logger.base import Logger



class ColoredFormatter(logging.Formatter):
    """Custom logging formatter rendering ANSI colored level badges.
        Formats the record in [%(asctime)s] [%(loglevel)s] [%(name)s]: %(message)s
    """

    RESET = "\033[0m"
    COLORS = {
        "DEBUG": "\033[36m",     # Cyan
        "INFO": "\033[32m",      # Green
        "WARNING": "\033[33m",   # Yellow
        "ERROR": "\033[31m",     # Red
        "CRITICAL": "\033[35m",  # Magenta
    }

    def format(self, record: logging.LogRecord) -> str:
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
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        log_level = getattr(logging, level.upper(), logging.INFO)
        extra_info = f" | metadata={metadata}" if metadata else ""
        self.logger.log(log_level, f"{message}{extra_info}")
