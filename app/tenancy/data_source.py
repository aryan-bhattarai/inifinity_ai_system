"""Maps the client id from a verified token to the database that client may query.

Layer: tenancy. ``DataSourceResolver`` is the interface business code uses; it hides how a
client's data source is found. ``SingleDatabaseResolver`` is today's implementation: every client
listed in ``DATA_SOURCE_CLIENT_IDS`` shares one configured database and any other client raises
``UnknownDataSourceError`` (fail closed, comparison is case-insensitive). The client id must come
from the signed token, never from the request body or headers. An empty client id (a session
with no client, as in the legacy Streamlit demo) is not refused and uses the database as before.
``parse_client_ids`` normalises the setting; ``get_data_source_resolver`` builds the cached
resolver from settings.

Depends on:
    - ``app.config``: ``get_settings`` for ``DATA_SOURCE_CLIENT_IDS``.
    - ``app.services.database_service``: ``DatabaseService``, the engine provider used.
    - ``sqlalchemy``: ``Engine`` type.

Used by:
    - ``app.tools.copomis_tools``: picks the data source for every tool call.
    - ``app.api.quick_questions_handler``: picks the database for quick questions.
    - ``tests.test_tenancy``, ``tests.test_quick_questions``.

Notes:
    - Replace ``SingleDatabaseResolver`` with a registry when clients get separate databases;
      callers only depend on the protocol. Row-level tenant isolation inside the shared tables
      is not provided here.
"""

from collections.abc import Callable
from functools import lru_cache
from typing import Protocol

from sqlalchemy.engine import Engine

from app.config import get_settings
from app.services.database_service import DatabaseService


class EngineProvider(Protocol):
    """Anything exposing the SQLAlchemy engine to query (DatabaseService satisfies this)."""

    engine: Engine


class UnknownDataSourceError(Exception):
    """No data source is configured for the client named in the token."""


class DataSourceResolver(Protocol):
    """Interface: returns the data source for a client, or raises ``UnknownDataSourceError``."""

    def for_client(self, client_id: str) -> EngineProvider:
        """Returns the data source for the client, or raises ``UnknownDataSourceError``."""
        ...


def parse_client_ids(raw: str) -> frozenset[str]:
    """Turns a comma-separated setting into a set of lowercase client ids, ignoring blanks."""
    return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())


class SingleDatabaseResolver:
    """All listed clients share one database. Any other client is refused.

    A session without a client id (the legacy Streamlit demo) uses the database as before.
    Replace this with a registry once clients have separate data sources.
    """

    def __init__(
        self, database_factory: Callable[[], EngineProvider], served_client_ids: frozenset[str]
    ) -> None:
        self._database_factory = database_factory
        self._served_client_ids = served_client_ids

    def for_client(self, client_id: str) -> EngineProvider:
        """Returns the shared database for a served client.

        Raises:
            UnknownDataSourceError: the non-empty client id is not in the served set.
        """
        if client_id and client_id.lower() not in self._served_client_ids:
            raise UnknownDataSourceError(f"No data source is configured for client '{client_id}'")
        return self._database_factory()


@lru_cache
def get_data_source_resolver() -> DataSourceResolver:
    """The process-wide resolver built from ``DATA_SOURCE_CLIENT_IDS``."""
    served = parse_client_ids(get_settings().DATA_SOURCE_CLIENT_IDS)
    return SingleDatabaseResolver(DatabaseService, served)
