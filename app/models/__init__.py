"""Domain models package.

Holds plain data models shared across layers. ``tags`` defines ``QueryTag`` (response
classification metadata, re-exported here), ``conversation_turn`` defines the persisted turn
record and its status enum, and ``conversation_history`` defines the read-side views used to
browse past chats. Models carry no infrastructure code.

Depends on:
    - ``app.models.tags``: re-exports ``QueryTag``.

Used by:
    - No module imports from ``app.models`` directly; callers import the submodules.
"""

from app.models.tags import QueryTag

__all__ = ["QueryTag"]
