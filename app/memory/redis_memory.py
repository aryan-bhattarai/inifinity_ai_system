import json
import redis
from typing import List, Any
from langchain_core.messages import messages_from_dict, message_to_dict, HumanMessage, AIMessage, BaseMessage
from app.memory.base import ShortTermMemory
from app.config import get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="Redis_Memory")

class RedisShortTermMemory(ShortTermMemory):
    """
    Redis implementation of Short-Term Memory.
    Automatically prunes older messages based on SHORT_TERM_MEMORY_WINDOW
    and sets a TTL on the thread key to prevent RAM exhaustion.
    """


    def __init__(self):
        self.settings = get_settings()
        self.client = redis.Redis.from_url(self.settings.REDIS_URL, decode_responses=True)
        self.window_size = self.settings.SHORT_TERM_MEMORY_WINDOW
        self.ttl = self.settings.SHORT_TERM_MEMORY_TTL_SECONDS

        self.logger = ConsoleLogger("REDIS_MEMORY")

    def _get_key(self, thread_id: str) -> str:
        return "memory:short_term:{thread_id}"

    def load(self, thread_id: str) -> List[BaseMessage]:
        """Loads and deserializes messages from Redis."""
        key = self._get_key(thread_id)
        try:
            data = self.client.get(key)
            if not data:
                return []
            
            dict_messages = json.loads(data)
            self.logger.info(f"Loaded messages from the memory for {thread_id}")
            
            return messages_from_dict(dict_messages)
        except Exception as e:
            self.logger.error(f"Failed to load memory for {thread_id}", metadata={"error": str(e)})
            return []

    def save(self, thread_id: str, messages: List[BaseMessage]) -> None:
        """
        Prunes the messages array to keep only the last N human interactions,
        serializes them, and saves to Redis with a TTL.
        """
        try:
            # PRUNING LOGIC: Find all HumanMessages
            human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
            
            # Keep only the last 'window_size' interactions
            if len(human_indices) >= self.window_size:
                pruned_messages = messages[human_indices[-self.window_size]:]
            else:
                pruned_messages = messages

            # TOKEN OPTIMIZATION: Filter out massive JSON Tool payloads from memory!
            # We only want to remember the user's question and our final natural language answer.
            # Keeping the raw database JSON from past turns will instantly blow up the Groq 6000 TPM limit.
            filtered_messages = []
            for m in pruned_messages:
                if isinstance(m, HumanMessage):
                    filtered_messages.append(m)
                elif isinstance(m, AIMessage) and not getattr(m, "tool_calls", None):
                    filtered_messages.append(m)
                # ToolMessages and AIMessages-with-tool-calls are intentionally dropped.

            # Serialize to LangChain standard dict format
            dict_messages = [message_to_dict(m) for m in filtered_messages]
            
            key = self._get_key(thread_id)
            self.client.set(key, json.dumps(dict_messages), ex=self.ttl)
            
            self.logger.info(f"Saved pruned memory to Redis", metadata={"thread_id": thread_id, "messages_retained": len(filtered_messages)})
        except Exception as e:
            self.logger.error(f"Failed to save memory for {thread_id}", metadata={"error": str(e)})

    def clear(self, thread_id: str) -> None:
        """Deletes the memory key from Redis."""
        try:
            self.client.delete(self._get_key(thread_id))
            self.logger.info(f"Cleared memory for {thread_id}")
        except Exception as e:
            self.logger.error(f"Failed to clear memory for {thread_id}", metadata={"error": str(e)})
