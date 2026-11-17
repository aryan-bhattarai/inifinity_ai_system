"""Assembly of the COPOMIS analytical agent as a compiled LangGraph.

Defines the routing (edge) functions and ``build_graph``, which registers every node from
``app.agent.nodes`` and connects them. Flow of a turn:

``load_memory_node`` -> ``security_node`` -> (violation: ``security_fallback_node``) else
``intent_classifier_node`` -> ``conversational_node`` / ``scope_guard_node`` (both go to
``response_tagger_node``) or an LLM executor (balance, ratio, trend, anomaly, comparison,
report orchestrator, validation, date resolver). An executor goes to ``tool_execution_node``
when its reply has tool calls, otherwise to ``grounding_check_node``, which passes the answer to
``response_tagger_node`` only if data was fetched for the question (else
``graceful_fallback_node``). Tool results pass through
``result_validator_node`` and ``route_from_validator``, which loops back to the executor, or
ends the loop on the retry budget (``graceful_fallback_node``). Once the total tool-call budget
is used up the executor gets one more turn to answer; a reply that still asks for tools goes to
``graceful_fallback_node``. Then ``response_tagger_node`` -> ``output_sanitization_node`` ->
(violation: ``security_fallback_node``) else ``persist_conversation_node``;
``graceful_fallback_node`` and ``security_fallback_node`` also lead to
``persist_conversation_node`` -> ``save_memory_node`` -> END.

State keys used for routing: ``security_violation``, ``route``, ``messages`` (last message
tool calls or ``ToolMessage``), ``tool_retries``, ``total_tool_calls``.

Depends on:
    - ``app.agent.nodes``: all node implementations.
    - ``app.agent.state``: ``AgentState`` schema.
    - ``app.config``: ``MAX_TOOL_RETRIES`` and ``MAX_TOTAL_TOOL_CALLS`` read at import time.
    - ``app.repositories``: conversation log repository interface and factory.
    - ``app.usage``: cost calculator interface and factory.
    - ``langgraph`` and ``langchain_core``: graph engine and message types.

Used by:
    - ``app.api.main``, ``streamlit_app.py``, ``scripts/run_50_questions_trace.py`` and
      ``tests/test_graph_async_sync.py``: call ``build_graph``.
    - ``app.agent``: re-exported from the package.

Notes:
    - Executors are registered as ``RunnableLambda`` with sync and async functions.
    - The conversation repository and cost calculator are injectable for tests.
    - Nothing is persisted before output sanitisation has run (or a fallback was chosen).
"""

from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, StateGraph

from app.agent.nodes.anomaly_executor_node import (
    anomaly_executor_node,
    async_anomaly_executor_node,
)

# Executors (Sync & Async)
from app.agent.nodes.balance_executor_node import (
    async_balance_executor_node,
    balance_executor_node,
)
from app.agent.nodes.comparison_executor_node import (
    async_comparison_executor_node,
    comparison_executor_node,
)
from app.agent.nodes.conversational_node import conversational_node
from app.agent.nodes.date_resolver_node import (
    async_date_resolver_node,
    date_resolver_node,
)
from app.agent.nodes.graceful_fallback_node import graceful_fallback_node
from app.agent.nodes.grounding_check_node import grounding_check_node, route_from_grounding
from app.agent.nodes.intent_classifier_node import (
    async_intent_classifier_node,
    intent_classifier_node,
)
from app.agent.nodes.load_memory_node import load_memory_node
from app.agent.nodes.output_sanitization_node import output_sanitization_node
from app.agent.nodes.persist_conversation_node import create_persist_conversation_node
from app.agent.nodes.ratio_executor_node import (
    async_ratio_executor_node,
    ratio_executor_node,
)
from app.agent.nodes.report_orchestrator_node import (
    async_report_orchestrator_node,
    report_orchestrator_node,
)
from app.agent.nodes.response_tagger_node import response_tagger_node
from app.agent.nodes.result_validator_node import result_validator_node
from app.agent.nodes.save_memory_node import save_memory_node
from app.agent.nodes.scope_guard_node import scope_guard_node
from app.agent.nodes.security_fallback_node import security_fallback_node
from app.agent.nodes.security_node import security_node
from app.agent.nodes.tool_execution_node import tool_execution_node
from app.agent.nodes.trend_executor_node import (
    async_trend_executor_node,
    trend_executor_node,
)
from app.agent.nodes.validation_executor_node import (
    async_validation_executor_node,
    validation_executor_node,
)
from app.agent.state import AgentState
from app.config import get_settings
from app.repositories.conversation_repository import ConversationLogRepository
from app.repositories.factory import create_conversation_log_repository
from app.usage.factory import create_cost_calculator
from app.usage.pricing import CostCalculator

MAX_RETRIES = get_settings().MAX_TOOL_RETRIES
MAX_TOTAL_TOOL_CALLS = get_settings().MAX_TOTAL_TOOL_CALLS


# --- Edge Functions ---


def check_security(state: AgentState) -> str:
    """Route to the refusal node on an input violation, else to the intent classifier."""
    return "security_fallback_node" if state.get("security_violation") else "intent_classifier_node"


def route_query(state: AgentState) -> str:
    """Map the classifier's ``route`` to a node name; unknown routes go to balance."""
    route = state.get("route", "")
    if route == "conversational_node":
        return "conversational_node"
    if route == "scope_guard":
        return "scope_guard_node"

    if route == "ratio_executor":
        return "ratio_executor_node"
    if route == "trend_executor":
        return "trend_executor_node"
    if route == "anomaly_executor":
        return "anomaly_executor_node"
    if route == "comparison_executor":
        return "comparison_executor_node"
    if route == "report_orchestrator":
        return "report_orchestrator_node"
    if route == "validation_executor":
        return "validation_executor_node"
    if route == "date_resolver":
        return "date_resolver_node"
    return "balance_executor_node"


def check_executor_tools(state: AgentState) -> str:
    """Go to tool execution when the last AI message has tool calls, else check the answer.

    Once the total call budget is used up, a reply that still asks for tools has no answer
    text, so the turn ends with the fixed apology instead of an empty answer. An answer goes
    to ``grounding_check_node``, which releases it only if data was fetched for the question.
    """
    messages = state.get("messages", [])
    if messages and hasattr(messages[-1], "tool_calls") and messages[-1].tool_calls:
        if state.get("total_tool_calls", 0) >= MAX_TOTAL_TOOL_CALLS:
            return "graceful_fallback_node"
        return "tool_execution_node"
    return "grounding_check_node"


def route_from_validator(state: AgentState) -> str:
    """Decide the step after tool validation.

    Retry budget exhausted: fallback. Otherwise return to the executor matching ``route`` so it
    can write the answer from the tool results; when the total call budget is used up,
    ``check_executor_tools`` stops any further tool request.
    """
    messages = state.get("messages", [])
    retries = state.get("tool_retries", 0)

    # Hard budget: too many errors → fallback with apology
    if retries >= MAX_RETRIES:
        return "graceful_fallback_node"

    route = state.get("route", "")

    if messages and isinstance(messages[-1], ToolMessage):
        if route == "ratio_executor":
            return "ratio_executor_node"
        if route == "trend_executor":
            return "trend_executor_node"
        if route == "anomaly_executor":
            return "anomaly_executor_node"
        if route == "comparison_executor":
            return "comparison_executor_node"
        if route == "report_orchestrator":
            return "report_orchestrator_node"
        if route == "validation_executor":
            return "validation_executor_node"
        if route == "date_resolver":
            return "date_resolver_node"
        return "balance_executor_node"
    return "response_tagger_node"


def route_from_date_resolver(state: AgentState) -> str:
    """Run requested date tools first, else hand over to the executor matching ``route``."""
    messages = state.get("messages", [])
    if messages and hasattr(messages[-1], "tool_calls") and messages[-1].tool_calls:
        return "tool_execution_node"

    route = state.get("route", "")
    if "ratio" in route:
        return "ratio_executor_node"
    if "trend" in route:
        return "trend_executor_node"
    if "comparison" in route:
        return "comparison_executor_node"
    if "anomaly" in route:
        return "anomaly_executor_node"
    if "report" in route:
        return "report_orchestrator_node"
    if "validation" in route:
        return "validation_executor_node"
    return "balance_executor_node"


def check_output_security(state: AgentState) -> str:
    """Route to the refusal node on an output violation, else to conversation persistence."""
    return (
        "security_fallback_node" if state.get("security_violation") else "persist_conversation_node"
    )


# --- Graph Builder ---


def build_graph(
    conversation_repository: ConversationLogRepository | None = None,
    cost_calculator: CostCalculator | None = None,
) -> StateGraph:
    """Builds the agent graph.

    Conversation logging dependencies are injectable for tests; by default they are
    created from settings (and logging is skipped if the audit credential is unset).
    """
    if conversation_repository is None:
        conversation_repository = create_conversation_log_repository()
    if cost_calculator is None:
        cost_calculator = create_cost_calculator()

    workflow = StateGraph(AgentState)

    workflow.add_node("load_memory_node", load_memory_node)
    workflow.add_node("security_node", security_node)
    workflow.add_node(
        "intent_classifier_node",
        RunnableLambda(intent_classifier_node, afunc=async_intent_classifier_node),
    )
    workflow.add_node("scope_guard_node", scope_guard_node)
    workflow.add_node("conversational_node", conversational_node)

    # Executors (Hybrid Sync/Async with RunnableLambda)
    workflow.add_node(
        "balance_executor_node",
        RunnableLambda(balance_executor_node, afunc=async_balance_executor_node),
    )
    workflow.add_node(
        "ratio_executor_node",
        RunnableLambda(ratio_executor_node, afunc=async_ratio_executor_node),
    )
    workflow.add_node(
        "trend_executor_node",
        RunnableLambda(trend_executor_node, afunc=async_trend_executor_node),
    )
    workflow.add_node(
        "anomaly_executor_node",
        RunnableLambda(anomaly_executor_node, afunc=async_anomaly_executor_node),
    )
    workflow.add_node(
        "comparison_executor_node",
        RunnableLambda(comparison_executor_node, afunc=async_comparison_executor_node),
    )
    workflow.add_node(
        "report_orchestrator_node",
        RunnableLambda(report_orchestrator_node, afunc=async_report_orchestrator_node),
    )
    workflow.add_node(
        "validation_executor_node",
        RunnableLambda(validation_executor_node, afunc=async_validation_executor_node),
    )
    workflow.add_node(
        "date_resolver_node",
        RunnableLambda(date_resolver_node, afunc=async_date_resolver_node),
    )

    workflow.add_node("grounding_check_node", grounding_check_node)
    workflow.add_node("tool_execution_node", tool_execution_node)
    workflow.add_node("result_validator_node", result_validator_node)
    workflow.add_node("response_tagger_node", response_tagger_node)
    workflow.add_node("output_sanitization_node", output_sanitization_node)
    workflow.add_node("graceful_fallback_node", graceful_fallback_node)
    workflow.add_node("security_fallback_node", security_fallback_node)
    workflow.add_node(
        "persist_conversation_node",
        create_persist_conversation_node(conversation_repository, cost_calculator),
    )
    workflow.add_node("save_memory_node", save_memory_node)

    workflow.set_entry_point("load_memory_node")
    workflow.add_edge("load_memory_node", "security_node")
    workflow.add_conditional_edges("security_node", check_security)
    workflow.add_conditional_edges("intent_classifier_node", route_query)

    executors = [
        "balance_executor_node",
        "ratio_executor_node",
        "trend_executor_node",
        "anomaly_executor_node",
        "comparison_executor_node",
        "report_orchestrator_node",
        "validation_executor_node",
    ]
    for ex in executors:
        workflow.add_conditional_edges(ex, check_executor_tools)
    workflow.add_conditional_edges("grounding_check_node", route_from_grounding)

    workflow.add_conditional_edges("date_resolver_node", route_from_date_resolver)

    workflow.add_edge("tool_execution_node", "result_validator_node")
    workflow.add_conditional_edges("result_validator_node", route_from_validator)

    workflow.add_edge("scope_guard_node", "response_tagger_node")
    workflow.add_edge("conversational_node", "response_tagger_node")
    workflow.add_edge("response_tagger_node", "output_sanitization_node")
    workflow.add_conditional_edges("output_sanitization_node", check_output_security)

    workflow.add_edge("graceful_fallback_node", "persist_conversation_node")
    workflow.add_edge("security_fallback_node", "persist_conversation_node")
    workflow.add_edge("persist_conversation_node", "save_memory_node")
    workflow.add_edge("save_memory_node", END)

    workflow = workflow.compile()

    # Disable graph drawing to prevent mermaid.ink API timeouts
    # workflow.get_graph().draw_mermaid_png(output_file_path="graph.png")

    return workflow
