from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, Optional
from app.logger.base import Logger


class JSONLogger(Logger):
    """JSON logger implementation emitting structured JSON lines."""

    def __init__(self, name: str, file_path: str = "logs/app.json.log") -> None:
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
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level.upper(),
            "name": self.name,
            "message": message,
            "metadata": metadata or {},
        }
        with open(self._file_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_entry) + "\n")
