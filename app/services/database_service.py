import urllib.parse

from sqlalchemy import create_engine, text

from app.config import get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="Database_Service")


_engine = None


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

            # TrustServerCertificate=yes is required for Driver 18 on localhost
            params = f"DRIVER={{{settings.SQL_DRIVER}}};SERVER={settings.SQL_SERVER};DATABASE={settings.SQL_DB};{auth};TrustServerCertificate=yes"

            # Build SQLAlchemy engine URL
            connection_url = (
                f"mssql+pyodbc:///?odbc_connect={urllib.parse.quote_plus(params)}"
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

