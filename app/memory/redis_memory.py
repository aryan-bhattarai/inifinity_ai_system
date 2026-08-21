import json

import redis
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    message_to_dict,
    messages_from_dict,
)

from app.config import get_settings
from app.logger.base import Logger
from app.logger.console import ConsoleLogger
from app.memory.base import ShortTermMemory

# logger = ConsoleLogger(name="Redis_Memory")


class RedisShortTermMemory(ShortTermMemory):
    """
    Redis implementation of Short-Term Memory.
    Automatically prunes older messages based on SHORT_TERM_MEMORY_WINDOW
    and sets a TTL on the thread key to prevent RAM exhaustion.
    """

    def __init__(self, logger: Logger | None = None):
        self.settings = get_settings()
        self.redis_client = redis.Redis.from_url(
            self.settings.REDIS_URL, decode_responses=True
        )
        self.window_size = self.settings.SHORT_TERM_MEMORY_WINDOW
        self.ttl = self.settings.SHORT_TERM_MEMORY_TTL_SECONDS

        self.logger = logger or ConsoleLogger("REDIS_MEMORY")

    def _get_key(self, thread_id: str) -> str:
        return "memory:short_term:{thread_id}"

    def _get_prune_messages(self, messages: list):
        human_count = 0
        for i in range(len(messages) - 1, -1, -1):
            if isinstance(messages[i], HumanMessage):
                human_count += 1
                if human_count == self.window_size:
                    return messages[i:]
        return messages

    def load(self, thread_id: str) -> list[BaseMessage]:
        """Loads and deserializes messages from Redis."""
        key = self._get_key(thread_id)
        try:
            data = self.redis_client.get(key)
            if not data:
                return []

            dict_messages = json.loads(data)
            self.logger.info(f"Loaded messages from the memory for {thread_id}")

            return messages_from_dict(dict_messages)
        except Exception as e:
            self.logger.error(
                f"Failed to load memory for {thread_id}", metadata={"error": str(e)}
            )
            return []

    def save(self, thread_id: str, messages: list[BaseMessage]) -> None:
        """
        Prunes the messages array to keep only the last N human interactions,
        serializes them, and saves to Redis with a TTL.
        """
        try:
            # PRUNING LOGIC: Find all HumanMessages
            pruned_messages = self._get_prune_messages(messages=messages)

            # TOKEN OPTIMIZATION: Filter out massive JSON Tool payloads from memory!
            # We only want to remember the user's question and our final natural language answer.
            # Keeping the raw database JSON from past turns will instantly blow up the Groq 6000 TPM limit.
            filtered_messages = []
            for m in pruned_messages:
                if (
                    isinstance(m, HumanMessage)
                    or isinstance(m, AIMessage)
                    and not getattr(m, "tool_calls", None)
                ):
                    filtered_messages.append(m)
                # ToolMessages and AIMessages-with-tool-calls are intentionally dropped.

            # Serialize to LangChain standard dict format
            dict_messages = [message_to_dict(m) for m in filtered_messages]

            key = self._get_key(thread_id)
            self.redis_client.set(key, json.dumps(dict_messages), ex=self.ttl)

            self.logger.info(
                "Saved pruned memory to Redis",
                metadata={
                    "thread_id": thread_id,
                    "messages_retained": len(filtered_messages),
                },
            )
        except Exception as e:
            self.logger.error(
                f"Failed to save memory for {thread_id}", metadata={"error": str(e)}
            )

    def clear(self, thread_id: str) -> None:
        """Deletes the memory key from Redis."""
        try:
            self.redis_client.delete(self._get_key(thread_id))
            self.logger.info(f"Cleared memory for {thread_id}")
        except Exception as e:
            self.logger.error(
                f"Failed to clear memory for {thread_id}", metadata={"error": str(e)}
            )
