import urllib.parse

from sqlalchemy import create_engine, text

from app.config import get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="Database_Service")


_engine = None


def build_connection_url(server: str, database: str, driver: str, auth: str) -> str:
    """Builds the SQLAlchemy mssql+pyodbc URL from an ODBC auth fragment."""
    # TrustServerCertificate=yes is required for Driver 18 on localhost
    params = f"DRIVER={{{driver}}};SERVER={server};DATABASE={database};{auth};TrustServerCertificate=yes"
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
                _engine = create_engine(connection_url, pool_pre_ping=True)
                logger.info(
                    f"DatabaseService initialized successfully against {settings.SQL_SERVER}/{settings.SQL_DB}"
                )
            except Exception as e:
                logger.error(
                    "Failed to initialize Database engine", metadata={"error": str(e)}
                )
                raise

        self.engine = _engine

