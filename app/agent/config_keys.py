"""Keys read from ``config["configurable"]``, shared by the API layer and graph nodes.

Single source of truth for the string keys of the LangGraph run config's ``configurable``
mapping, so the code that builds the config and the nodes that read it cannot drift apart.
Constants only; no behaviour.

Used by:
    - ``app.agent.turn_config``: writes these keys when building the per-turn config.
    - ``app.agent.nodes.persist_conversation_node``: reads conversation id, start time,
      usage collector and user context.
    - ``app.api.main``: reads ``TURN_STARTED_AT_KEY``.
    - ``tests.test_conversation_log``: builds configs with these keys.
"""

THREAD_ID_KEY = "thread_id"
USER_CONTEXT_KEY = "user_context"
CONVERSATION_ID_KEY = "conversation_id"
TURN_STARTED_AT_KEY = "turn_started_at"
USAGE_COLLECTOR_KEY = "usage_collector"
