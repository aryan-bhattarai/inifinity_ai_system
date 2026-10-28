"""Package of replaceable logger implementations behind the ``Logger`` interface.

``Logger`` (base.py) is the abstract interface with ``debug``/``info``/``warning``/``error``/
``critical`` helpers over one abstract ``log``. Implementations: ``ConsoleLogger`` (console.py,
colored stdout), ``FileLogger`` (file.py, plain text file), ``JSONLogger`` (json.py, JSON lines)
and ``DatabaseLogger`` (db.py, DB-API connection). redaction.py provides helpers for keeping
sensitive text out of logs.

Depends on:
    - ``app.logger.base``, ``app.logger.console``, ``app.logger.db``, ``app.logger.file``,
      ``app.logger.json``: re-exports.

Used by:
    - ``app.validator.llm_output_validator``: imports ``ConsoleLogger`` and ``Logger`` from the
      package. Most other modules import the submodules directly.
"""

from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.logger.db import DatabaseLogger
from app.logger.file import FileLogger
from app.logger.json import JSONLogger

__all__ = [
    "ConsoleLogger",
    "DatabaseLogger",
    "FileLogger",
    "JSONLogger",
    "Logger",
]
