"""Process-wide SQL Server engine provider and connection URL builder.

``build_connection_url`` turns server, database, driver and an ODBC auth fragment into a
SQLAlchemy ``mssql+pyodbc`` URL (with ``TrustServerCertificate=yes``). ``DatabaseService``
lazily creates one shared pooled engine (``pool_pre_ping``) the first time it is instantiated
and exposes it as ``.engine``. It uses SQL authentication when ``SQL_USER`` and ``SQL_PASSWORD``
are set and Windows (trusted) authentication otherwise. Credentials come from settings only and
are never logged; the server and database names are logged. This is the read engine; the
write-scoped audit engine is built separately in ``audit_database_service``.

Depends on:
    - ``app.config``: ``get_settings`` for server, database, driver and credentials.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``sqlalchemy``: ``create_engine``.

Used by:
    - ``app.services.copomis_data_service`` and ``app.services.user_service``: query execution.
    - ``app.services.audit_database_service``: reuses ``build_connection_url``.
    - ``app.repositories.factory``: read engine for the history repository.
    - ``app.tenancy.data_source``: default engine provider per client.
    - ``app.auth.factory``: reuses ``build_connection_url``.
    - ``scripts/run_all_aggregations.py``, ``scripts/test_golden.py``: manual scripts.

Notes:
    - The engine is a module-level global shared by all instances and all clients.
"""

import urllib.parse

from sqlalchemy import create_engine

from app.config import get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="Database_Service")


_engine = None


def build_connection_url(server: str, database: str, driver: str, auth: str) -> str:
    """Builds the SQLAlchemy mssql+pyodbc URL from an ODBC auth fragment."""
    # TrustServerCertificate=yes is required for Driver 18 on localhost
    params = (
        f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};{auth};TrustServerCertificate=yes"
    )
    return f"mssql+pyodbc:///?odbc_connect={urllib.parse.quote_plus(params)}"


class DatabaseService:
    """
    Enterprise Database Service wrapping SQLAlchemy.
    Manages connection pooling and provides abstract query execution against SQL Server.
    """

    def __init__(self):
        global _engine

        if _engine is None:
            settings = get_settings()

            # Build raw pyodbc connection string
            if settings.SQL_USER and settings.SQL_PASSWORD:
                auth = f"UID={settings.SQL_USER};PWD={settings.SQL_PASSWORD}"
                logger.info("Connecting via SQL Server Authentication")
            else:
                auth = "Trusted_Connection=yes"
                logger.info("Connecting via Windows Authentication")

            connection_url = build_connection_url(
                settings.SQL_SERVER, settings.SQL_DB, settings.SQL_DRIVER, auth
            )

            try:
                _engine = create_engine(
                    connection_url,
                    pool_pre_ping=True,
                    connect_args={"timeout": settings.DB_CONNECT_TIMEOUT_SECONDS},
                )
                logger.info(
                    f"DatabaseService initialized successfully against {settings.SQL_SERVER}/{settings.SQL_DB}"
                )
            except Exception as e:
                logger.error("Failed to initialize Database engine", metadata={"error": str(e)})
                raise

        self.engine = _engine
