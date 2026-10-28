"""Abstract interface for short-term (per-thread) conversation memory.

Defines ``ShortTermMemory``, the contract the agent graph relies on to load, save and clear the
recent message history of one conversation thread. It is the only thing business logic should
know about memory, which keeps the storage backend replaceable (Redis today). Implementations
are responsible for pruning history to a window and for dropping bulky payloads.

The thread id is opaque to this interface. Tenancy and isolation are enforced by how the id is
built (see ``app.memory.thread_key``), not by the memory implementation.

Depends on:
    - ``abc`` and ``typing``: standard library only; no project imports.

Used by:
    - ``app.memory.redis_memory``: ``RedisShortTermMemory`` implements this interface.
    - ``app.memory`` (package ``__init__``): re-exports it.

Notes:
    - Long-term memory must stay a separate abstraction; do not add it here.
"""

from abc import ABC, abstractmethod
from typing import Any


class ShortTermMemory(ABC):
    """
    Abstract interface for Short-Term Memory implementations.
    Enterprise rule: Memory implementation should be replaceable.
    """

    @abstractmethod
    def load(self, thread_id: str) -> list[Any]:
        """
        Load the pruned conversation history for a specific thread.
        Should return a list of LangChain BaseMessage objects or compatible dicts.
        """

    @abstractmethod
    def save(self, thread_id: str, messages: list[Any]) -> None:
        """
        Save and prune the conversation history for a specific thread.
        This method is responsible for keeping only the most recent N interactions
        based on the configuration, and filtering out massive payloads.
        """

    @abstractmethod
    def clear(self, thread_id: str) -> None:
        """
        Completely wipe the short-term memory for a thread.
        """
