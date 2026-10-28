"""Factories that build the conversation log and history repositories.

``create_conversation_log_repository`` returns the SQL Server write repository bound to the
dedicated audit engine, or ``None`` when ``CONVERSATION_LOG_ENABLED`` is off or the audit
credentials are missing (it logs the reason and persistence is simply disabled; callers must
handle ``None``). ``create_conversation_history_repository`` returns the read repository on the
regular read engine. Keeping the choice of implementation here lets the rest of the code depend
on the repository interfaces only.

Depends on:
    - ``app.config``: ``get_settings`` for ``CONVERSATION_LOG_ENABLED``.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``app.repositories.*``: the two interfaces and both SQL Server implementations.
    - ``app.services.audit_database_service``: the write-scoped audit engine.
    - ``app.services.database_service``: the shared read engine (``DatabaseService``).

Used by:
    - ``app.agent.graph``: builds the log repository for the persistence node.
    - ``app.api.main``: builds the log and history repositories at startup.
    - ``streamlit_app.py``: builds the history repository for the demo UI.
"""

from app.config import get_settings
from app.logger.console import ConsoleLogger
from app.repositories.conversation_history_repository import (
    ConversationHistoryRepository,
)
from app.repositories.conversation_repository import ConversationLogRepository
from app.repositories.sqlserver_conversation_history_repository import (
    SqlServerConversationHistoryRepository,
)
from app.repositories.sqlserver_conversation_repository import (
    SqlServerConversationRepository,
)
from app.services.audit_database_service import (
    AuditCredentialsMissingError,
    create_audit_engine,
)
from app.services.database_service import DatabaseService

logger = ConsoleLogger(name="Repository_Factory")


def create_conversation_log_repository() -> ConversationLogRepository | None:
    """Builds the configured repository, or None when persistence is disabled/unconfigured."""
    settings = get_settings()
    if not settings.CONVERSATION_LOG_ENABLED:
        logger.info("Conversation log disabled by configuration")
        return None
    try:
        return SqlServerConversationRepository(create_audit_engine(settings))
    except AuditCredentialsMissingError as exc:
        logger.warning(f"Conversation log disabled: {exc}")
        return None


def create_conversation_history_repository() -> ConversationHistoryRepository:
    """Builds the read-side repository on the regular (read) engine."""
    return SqlServerConversationHistoryRepository(DatabaseService().engine)
