"""Short-term conversation memory package: the interface and its Redis implementation.

This package holds the replaceable short-term memory layer used by the agent graph. The base
interface lives in ``base`` (``ShortTermMemory``), the Redis-backed implementation in
``redis_memory`` (``RedisShortTermMemory``), the shared Redis connection and its startup
safety check in ``redis_client``, and the tenant/user/branch-scoped thread id builder in
``thread_key``. Only ``ShortTermMemory`` and ``RedisShortTermMemory`` are re-exported here.
Long-term memory is a separate concern and does not live in this package.

Depends on:
    - ``app.memory.base``: re-exports the ``ShortTermMemory`` interface.
    - ``app.memory.redis_memory``: re-exports ``RedisShortTermMemory``.

Used by:
    - No module imports names from ``app.memory`` directly; callers import the submodules.
      Importing any ``app.memory.*`` submodule still runs this file, so it imports ``redis``
      and ``langchain_core`` through ``redis_memory``.
"""

from app.memory.base import ShortTermMemory
from app.memory.redis_memory import RedisShortTermMemory

__all__ = ["RedisShortTermMemory", "ShortTermMemory"]
