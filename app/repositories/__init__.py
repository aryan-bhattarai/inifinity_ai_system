"""Repository package: persistence interfaces and their SQL Server implementations.

Repositories keep business logic independent of the database vendor. This package holds the
conversation log write interface (``conversation_repository``), the history read interface
(``conversation_history_repository``), their SQL Server implementations
(``sqlserver_conversation_repository`` and ``sqlserver_conversation_history_repository``) and
``factory`` that wires them to the right engine. Only the log repository interface and its
write error are re-exported here.

Depends on:
    - ``app.repositories.conversation_repository``: re-exports ``ConversationLogRepository``
      and ``ConversationLogWriteError``.

Used by:
    - No module imports names from ``app.repositories`` directly; callers import the submodules.
"""

from app.repositories.conversation_repository import (
    ConversationLogRepository,
    ConversationLogWriteError,
)

__all__ = ["ConversationLogRepository", "ConversationLogWriteError"]
