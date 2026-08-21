from typing import Literal

from langchain_core.messages import ToolMessage
from langgraph.graph import END, StateGraph

from app.agent.nodes.analytics_node import analytics_node
from app.agent.nodes.graceful_fallback_node import graceful_fallback_node
from app.agent.nodes.graphing_node import graphing_node
from app.agent.nodes.llm_reasoner_node import llm_reasoner_node
from app.agent.nodes.load_memory_node import load_memory_node
from app.agent.nodes.long_term_memory_node import long_term_memory_node
from app.agent.nodes.output_sanitization_node import output_sanitization_node
from app.agent.nodes.presenter_node import presenter_node
from app.agent.nodes.save_memory_node import save_memory_node
from app.agent.nodes.security_fallback_node import security_fallback_node
from app.agent.nodes.security_node import security_node
from app.agent.nodes.semantic_cache_node import semantic_cache_node
from app.agent.nodes.tool_execution_node import tool_execution_node
from app.agent.nodes.tool_validator_node import tool_validator_node
from app.agent.state import AgentState
from app.config import get_settings

MAX_RETRIES = get_settings().MAX_TOOL_RETIRES


def should_continue_from_llm(
    state: AgentState,
) -> Literal["tool_validator_node", "presenter_node"]:
    """Edge logic: Check if LLM requested a tool call or finished its response."""
    messages = state.get("messages", [])
    if not messages:
        return "presenter_node"

    last_msg = messages[-1]
    # If the LLM generated tool calls, route to the validator
    if hasattr(last_msg, "tool_calls") and last_msg.tool_calls:
        return "tool_validator_node"

    # Otherwise, it gave a final answer
    return "presenter_node"


def should_execute_tools(
    state: AgentState,
) -> Literal["tool_execution_node", "graceful_fallback_node", "llm_reasoner_node"]:
    """Edge logic: Check if tools passed validation or if we need to retry."""
    messages = state.get("messages", [])
    retries = state.get("tool_retries", 0)

    if retries >= MAX_RETRIES:
        return "graceful_fallback_node"

    # If the last message is a ToolMessage, it means the validator rejected the tool call
    # and appended an error message. Route back to LLM to self-correct.
    if messages and isinstance(messages[-1], ToolMessage):
        return "llm_reasoner_node"

    # If it's still an AIMessage, validation passed. Execute it.
    return "tool_execution_node"


def build_graph() -> StateGraph:
    """Constructs the LangGraph orchestrator state machine."""
    workflow = StateGraph(AgentState)

    # Add all nodes
    workflow.add_node("security_node", security_node)
    workflow.add_node("semantic_cache_node", semantic_cache_node)
    workflow.add_node("llm_reasoner_node", llm_reasoner_node)
    workflow.add_node("tool_validator_node", tool_validator_node)
    workflow.add_node("tool_execution_node", tool_execution_node)
    workflow.add_node("analytics_node", analytics_node)
    workflow.add_node("graphing_node", graphing_node)
    workflow.add_node("long_term_memory_node", long_term_memory_node)
    workflow.add_node("presenter_node", presenter_node)
    workflow.add_node("output_sanitization_node", output_sanitization_node)
    workflow.add_node("graceful_fallback_node", graceful_fallback_node)
    workflow.add_node("security_fallback_node", security_fallback_node)
    workflow.add_node("load_memory_node", load_memory_node)
    workflow.add_node("save_memory_node", save_memory_node)

    # Define Edges
    workflow.set_entry_point("load_memory_node")

    workflow.add_edge("load_memory_node", "security_node")

    def check_security(
        state: AgentState,
    ) -> Literal["security_fallback_node", "semantic_cache_node"]:
        return (
            "security_fallback_node"
            if state.get("security_violation")
            else "semantic_cache_node"
        )

    workflow.add_conditional_edges("security_node", check_security)
    workflow.add_edge("semantic_cache_node", "llm_reasoner_node")

    # Conditional routing out of LLM Reasoner
    workflow.add_conditional_edges("llm_reasoner_node", should_continue_from_llm)

    # Conditional routing out of Tool Validator
    workflow.add_conditional_edges("tool_validator_node", should_execute_tools)

    # Linear flow after tool execution
    workflow.add_edge("tool_execution_node", "analytics_node")
    workflow.add_edge("analytics_node", "graphing_node")
    workflow.add_edge("graphing_node", "long_term_memory_node")
    # Loop back to LLM to digest the fetched API data
    workflow.add_edge("long_term_memory_node", "llm_reasoner_node")

    workflow.add_edge("presenter_node", "output_sanitization_node")

    def check_output_security(
        state: AgentState,
    ) -> Literal["security_fallback_node", "save_memory_node"]:
        return (
            "security_fallback_node"
            if state.get("security_violation")
            else "save_memory_node"
        )

    # Exit points
    workflow.add_conditional_edges("output_sanitization_node", check_output_security)
    workflow.add_edge("graceful_fallback_node", "save_memory_node")
    workflow.add_edge("security_fallback_node", "save_memory_node")
    workflow.add_edge("save_memory_node", END)

    # return workflow.compile()
    graph = workflow.compile()

    image2 = graph.get_graph().draw_png()

    with open("graph2.jpg", "wb") as f:
        f.write(image2)

    return graph
