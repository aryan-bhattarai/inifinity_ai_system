import logging
from pathlib import Path
from typing import Any, Dict, Optional
from app.logger.base import Logger


class FileLogger(Logger):
    """File logger implementation writing formatted plain-text log records."""

    def __init__(self, name: str, file_path: str = "logs/app.log") -> None:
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
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        log_level = getattr(logging, level.upper(), logging.INFO)
        extra_info = f" | metadata={metadata}" if metadata else ""
        self.logger.log(log_level, f"{message}{extra_info}")
