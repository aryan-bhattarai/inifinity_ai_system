"""Database-backed logger writing records through a DB-API connection.

``DatabaseLogger`` inserts one row per log call into a ``logs`` table (time, level, logger name,
message, metadata), creating the table first if needed. The connection is injected, keeping the
logger independent of any database vendor in its interface. With no connection configured, ``log``
is a no-op.

Depends on:
    - ``app.logger.base``: ``Logger`` interface.

Used by:
    - ``app.logger`` package re-export only; no other importers (not wired into the app).

Notes:
    - The SQL is SQLite-style (``AUTOINCREMENT``, ``IF NOT EXISTS``); it is not valid on SQL
      Server. It executes statements without committing and stores the numeric level and the raw
      ``metadata`` object, so it is not ready for production use as is.
"""

import logging
import time
from typing import Any

from app.logger.base import Logger


class DatabaseLogger(Logger):
    """Database logger implementation writing structured audit log records."""

    def __init__(self, name: str, connection: Any = None) -> None:
        """Store the logger ``name`` and an optional DB-API ``connection``."""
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
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Insert one log row when a connection is configured; otherwise do nothing."""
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
                metadata,
            )
