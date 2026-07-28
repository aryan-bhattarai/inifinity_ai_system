from abc import ABC, abstractmethod
from typing import List, Dict, Any

class ShortTermMemory(ABC):
    """
    Abstract interface for Short-Term Memory implementations.
    Enterprise rule: Memory implementation should be replaceable.
    """

    @abstractmethod
    def load(self, thread_id: str) -> List[Any]:
        """
        Load the pruned conversation history for a specific thread.
        Should return a list of LangChain BaseMessage objects or compatible dicts.
        """
        pass

    @abstractmethod
    def save(self, thread_id: str, messages: List[Any]) -> None:
        """
        Save and prune the conversation history for a specific thread.
        This method is responsible for keeping only the most recent N interactions
        based on the configuration, and filtering out massive payloads.
        """
        pass

    @abstractmethod
    def clear(self, thread_id: str) -> None:
        """
        Completely wipe the short-term memory for a thread.
        """
        pass
