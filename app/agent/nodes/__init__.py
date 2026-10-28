"""Graph nodes of the COPOMIS analytical agent, one module per processing step.

Each module defines one node (a function taking ``AgentState`` and returning a partial state
update) and is wired together in ``app.agent.graph``. Modules: ``load_memory_node`` and
``save_memory_node`` (short-term memory), ``security_node`` and ``security_fallback_node``
(input guard and refusal), ``intent_classifier_node`` (route selection),
``scope_guard_node`` and ``conversational_node`` (answers without an executor LLM), the
``*_executor_node`` modules plus ``report_orchestrator_node`` and ``date_resolver_node``
(tool-calling LLM steps), ``tool_execution_node`` and ``result_validator_node`` (run and check
tools), ``response_tagger_node``, ``output_sanitization_node``, ``graceful_fallback_node`` and
``persist_conversation_node`` (output side and audit logging).

Used by:
    - ``app.agent.graph``: imports and registers the nodes.
"""
