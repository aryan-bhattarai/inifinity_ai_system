from typing import Any, Dict, Optional
from app.logger.base import Logger
import time
import logging

class DatabaseLogger(Logger):
    """Database logger implementation writing structured audit log records."""

    def __init__(self, name: str, connection: Any = None) -> None:
        self._connection = connection
        self.name = name

    @property
    def connection(self) -> Any:
        """Returns active database connection instance."""
        return self._connection

    def log(
        self,
        level: str,
        message: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if self._connection:
            cursor = self._connection.cursor()
            cursor.execute(
                """
                    CREATE TABLE IF NOT EXISTS logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        asctime VARCHAR(50),
                        loglevel VARCHAR(50),
                        name VARCHAR(50),
                        message TEXT NOT NULL,
                        metadata TEXT
                    )
                """
            )

            cursor.execute(
                "INSERT INTO logs (asctime, loglevel, name, message, metadata) VALUES (?, ?, ?, ?, ?)", 
                time.asctime(),
                getattr(logging, level.upper(), logging.INFO),
                self.name,         
                message,
                metadata
            )
