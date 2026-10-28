"""Factory for the write-scoped SQL Server engine used only for the conversation log.

``create_audit_engine`` builds a SQLAlchemy engine from the dedicated ``SQL_AUDIT_USER`` and
``SQL_AUDIT_PASSWORD`` settings. It requires explicit SQL credentials and deliberately never
falls back to the read engine's identity or to Windows authentication, so the audit writer has
least privilege and the read path cannot write. When the credentials are missing it raises
``AuditCredentialsMissingError``. Only the server and database names are logged; the password
is never logged.

Depends on:
    - ``app.config``: ``Settings`` with the audit credentials and server settings.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``app.services.database_service``: ``build_connection_url``.
    - ``sqlalchemy``: ``create_engine``.

Used by:
    - ``app.repositories.factory``: builds the engine for the conversation log repository.
"""

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.config import Settings
from app.logger.console import ConsoleLogger
from app.services.database_service import build_connection_url

logger = ConsoleLogger(name="Audit_Database_Service")


class AuditCredentialsMissingError(Exception):
    """Raised when the dedicated audit DB credential is not configured."""


def create_audit_engine(settings: Settings) -> Engine:
    """Builds the write-scoped engine used only for the conversation log.

    Requires explicit SQL credentials. It deliberately never falls back to the
    read engine's identity or to Windows authentication.
    """
    if not (settings.SQL_AUDIT_USER and settings.SQL_AUDIT_PASSWORD):
        raise AuditCredentialsMissingError(
            "SQL_AUDIT_USER and SQL_AUDIT_PASSWORD must be set to persist conversations"
        )

    auth = f"UID={settings.SQL_AUDIT_USER};PWD={settings.SQL_AUDIT_PASSWORD}"
    url = build_connection_url(settings.SQL_SERVER, settings.SQL_DB, settings.SQL_DRIVER, auth)
    engine = create_engine(
        url, pool_pre_ping=True, connect_args={"timeout": settings.DB_CONNECT_TIMEOUT_SECONDS}
    )
    logger.info(
        "Audit engine initialized",
        metadata={"server": settings.SQL_SERVER, "database": settings.SQL_DB},
    )
    return engine
