"""Public exports of the LangGraph analytical agent package.

Package for the COPOMIS analytical agent: ``graph`` wires the nodes in ``nodes/`` into a
compiled LangGraph, ``state`` defines the shared ``AgentState``, ``turn_config`` builds the
per-turn run config used by every frontend, ``config_keys`` names the ``configurable`` keys,
and ``utils`` holds helpers shared by the executor nodes. This module re-exports
``build_graph`` and ``AgentState``.

Depends on:
    - ``app.agent.graph``: ``build_graph`` factory.
    - ``app.agent.state``: ``AgentState`` typed dict.

Used by:
    - No importers of the package-level names; callers import ``app.agent.graph`` and
      ``app.agent.state`` directly.

Notes:
    - Importing this package imports ``app.agent.graph``, which reads settings at import time.
"""

from app.agent.graph import build_graph
from app.agent.state import AgentState

__all__ = [
    "AgentState",
    "build_graph",
]
