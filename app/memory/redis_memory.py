"""Redis implementation of short-term conversation memory.

Defines ``RedisShortTermMemory``, which stores the recent messages of one thread as a JSON
list of LangChain message dicts under the key ``memory:short_term:<thread_id>`` with a TTL. On
save it keeps only the last ``SHORT_TERM_MEMORY_WINDOW`` human turns and drops tool messages
and AI messages that carry tool calls, so raw database payloads never enter memory or the
next prompt.

Isolation rules: the key is derived only from the thread id, so tenant isolation depends on
the id being built by ``app.memory.thread_key.build_thread_id`` (client, user, branch-scope
fingerprint and conversation). Empty or blank thread ids are rejected with ``ValueError``.
Thread ids are logged only as fingerprints, never in clear. Load, save and clear catch
backend errors, log them and carry on: a failed load returns an empty history (fail-open to no
memory) and a failed save or clear is silent to the caller.

Depends on:
    - ``app.config``: window size and TTL settings.
    - ``app.logger.base``, ``app.logger.console``: structured logging.
    - ``app.logger.redaction``: ``fingerprint`` to hash thread ids for logs.
    - ``app.memory.base``: the ``ShortTermMemory`` interface.
    - ``app.memory.redis_client``: the shared Redis client.
    - ``langchain_core``: message classes and (de)serialization helpers.

Used by:
    - ``app.agent.nodes.load_memory_node``: loads history at the start of a turn.
    - ``app.agent.nodes.save_memory_node``: saves history at the end of a turn.
    - ``tests/test_memory_isolation.py``: isolation tests with a fake Redis.
"""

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
from app.logger.redaction import fingerprint
from app.memory.base import ShortTermMemory
from app.memory.redis_client import get_redis_client

# logger = ConsoleLogger(name="Redis_Memory")


class RedisShortTermMemory(ShortTermMemory):
    """
    Redis implementation of Short-Term Memory.
    Automatically prunes older messages based on SHORT_TERM_MEMORY_WINDOW
    and sets a TTL on the thread key to prevent RAM exhaustion.
    """

    def __init__(self, logger: Logger | None = None, client: redis.Redis | None = None):
        self.settings = get_settings()
        self.redis_client = client or get_redis_client()
        self.window_size = self.settings.SHORT_TERM_MEMORY_WINDOW
        self.ttl = self.settings.SHORT_TERM_MEMORY_TTL_SECONDS

        self.logger = logger or ConsoleLogger("REDIS_MEMORY")

    def _get_key(self, thread_id: str) -> str:
        """Build the Redis key; reject an empty or blank thread id."""
        if not thread_id or not thread_id.strip():
            raise ValueError("A memory thread id is required")
        return f"memory:short_term:{thread_id}"

    def _get_prune_messages(self, messages: list):
        """Return the suffix starting at the Nth most recent human message (N = window)."""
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
            self.logger.info(f"Loaded messages from the memory for {fingerprint(thread_id)}")

            return messages_from_dict(dict_messages)
        except Exception as e:
            self.logger.error(
                f"Failed to load memory for {fingerprint(thread_id)}", metadata={"error": str(e)}
            )
            return []

    def save(self, thread_id: str, messages: list[BaseMessage]) -> None:
        """
        Prunes the messages array to keep only the last N human interactions,
        serializes them, and saves to Redis with a TTL.
        """
        key = self._get_key(thread_id)
        try:
            # PRUNING LOGIC: Find all HumanMessages
            pruned_messages = self._get_prune_messages(messages=messages)

            # TOKEN OPTIMIZATION: Filter out massive JSON Tool payloads from memory!
            # We only want to remember the user's question and our final natural language answer.
            # Keeping the raw database JSON from past turns will instantly blow up the Groq 6000 TPM limit.
            filtered_messages = []
            for m in pruned_messages:
                if isinstance(m, HumanMessage) or (
                    isinstance(m, AIMessage) and not getattr(m, "tool_calls", None)
                ):
                    filtered_messages.append(m)
                # ToolMessages and AIMessages-with-tool-calls are intentionally dropped.

            # Serialize to LangChain standard dict format
            dict_messages = [message_to_dict(m) for m in filtered_messages]

            self.redis_client.set(key, json.dumps(dict_messages), ex=self.ttl)

            self.logger.info(
                "Saved pruned memory to Redis",
                metadata={
                    "thread": fingerprint(thread_id),
                    "messages_retained": len(filtered_messages),
                },
            )
        except Exception as e:
            self.logger.error(
                f"Failed to save memory for {fingerprint(thread_id)}", metadata={"error": str(e)}
            )

    def clear(self, thread_id: str) -> None:
        """Deletes the memory key from Redis."""
        key = self._get_key(thread_id)
        try:
            self.redis_client.delete(key)
            self.logger.info(f"Cleared memory for {fingerprint(thread_id)}")
        except Exception as e:
            self.logger.error(
                f"Failed to clear memory for {fingerprint(thread_id)}", metadata={"error": str(e)}
            )
