from typing import Any, List, Optional
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver


class CheckpointManager:
    """Manages short-term memory checkpointing for conversational threads using LangGraph."""

    def __init__(
        self,
        checkpointer: Optional[BaseCheckpointSaver] = None,
    ) -> None:
        self._checkpointer: BaseCheckpointSaver = checkpointer or MemorySaver()

    def getCheckpointer(self) -> BaseCheckpointSaver:
        """Return the active LangGraph BaseCheckpointSaver instance."""
        return self._checkpointer

    def getState(self, thread_id: str) -> Optional[Any]:
        """Fetch current state snapshot tuple for a specified conversation thread ID."""
        config = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": "",
            }
        }
        return self._checkpointer.get_tuple(config)

    def listCheckpoints(self, thread_id: str) -> List[Any]:
        """List snapshot trajectory history for a specified thread ID."""
        config = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": "",
            }
        }
        return list(self._checkpointer.list(config))
