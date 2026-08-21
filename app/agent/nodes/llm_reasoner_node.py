from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from app.agent.state import AgentState
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.tools import all_tools, dashboard_tools
from app.tools.sql_tools import sql_tools

logger = ConsoleLogger(name="LangGraph_nodes")


def llm_reasoner_node(state: AgentState) -> dict[str, Any]:
    """
    The brain. Analyzes the sanitized query and decides which tools to call.
    """
    messages = state.get("messages", [])

    from app.prompts.agent_prompts import MAIN_AGENT_PROMPT

    # --- SYSTEM PROMPT INJECTION ---
    sys_prompt = SystemMessage(content=MAIN_AGENT_PROMPT)

    # --- CONTEXT EXHAUSTION FIX ---
    # We prune the history to keep only the last 2 user interactions (along with their tool calls/responses)
    # and then prepend the persistent SystemMessage to the very beginning.
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(human_indices) >= 2:
        recent_messages = messages[human_indices[-2] :]
    else:
        recent_messages = messages

    final_messages = [sys_prompt] + recent_messages

    # --- DYNAMIC TOOL BINDING ---
    # Check if the AI has fetched data in this current conversation turn.
    has_fetched_data = any(isinstance(m, ToolMessage) for m in recent_messages)

    if has_fetched_data:
        # Data is present! Expose all tools (including generate_analytics_chart).
        tools = all_tools
    else:
        # First pass: Force data fetching. Hide charting tools to prevent hallucination.
        tools = dashboard_tools + sql_tools

    llm_service = LLMService()
    llm_service.bind_tools(tools)

    response = llm_service.invoke(final_messages)

    return {"messages": [response]}
