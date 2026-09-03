from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from app.agent.state import AgentState
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.tools import all_tools, copomis_tools
from app.tools.sql_tools import sql_tools

logger = ConsoleLogger(name="LangGraph_nodes")


def llm_reasoner_node(state: AgentState) -> dict[str, Any]:
    """
    The brain. Analyzes the user query (with intent context) and decides which tools to call.
    Dynamically binds tools based on whether data has already been fetched.
    """
    messages = state.get("messages", [])

    from app.prompts.agent_prompts import MAIN_AGENT_PROMPT

    # Inject intent context into the system prompt
    category = state.get("category", "")
    intent = state.get("intent", "")
    required_metrics = state.get("required_metrics", [])
    time_dimension = state.get("time_dimension", "")

    intent_context = ""
    if category:
        intent_context = (
            f"\n\nQUERY CONTEXT (from intent classifier):\n"
            f"- Category: {category}\n"
            f"- Intent: {intent}\n"
            f"- Required metrics: {', '.join(required_metrics) if required_metrics else 'None specified'}\n"
            f"- Time dimension: {time_dimension}\n"
            f"Use this context to guide your tool selection and response."
        )

    sys_prompt = SystemMessage(content=MAIN_AGENT_PROMPT + intent_context)

    # Context exhaustion fix: prune to last 2 user interactions
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(human_indices) >= 2:
        recent_messages = messages[human_indices[-2]:]
    else:
        recent_messages = messages

    final_messages = [sys_prompt] + list(recent_messages)

    # Dynamic tool binding based on whether data has been fetched
    has_fetched_data = any(isinstance(m, ToolMessage) for m in recent_messages)

    if has_fetched_data:
        # Data is present — expose all tools including chart generation
        tools = all_tools
    else:
        # First pass — only data fetching tools, no charting
        tools = copomis_tools + sql_tools

    llm_service = LLMService()
    llm_service.bind_tools(tools)

    response = llm_service.invoke(final_messages)

    return {"messages": [response]}
