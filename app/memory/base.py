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
