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
