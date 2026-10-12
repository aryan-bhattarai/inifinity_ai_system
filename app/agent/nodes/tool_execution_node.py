from typing import Any

from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.tools import all_tools

logger = ConsoleLogger(name="LangGraph_nodes")


def tool_execution_node(state: AgentState) -> dict[str, Any]:
    """Executes validated tool calls with branch access control.

    Passes the user_context from the graph state into each tool's
    RunnableConfig so that branch enforcement happens at the tool level.
    """
    messages = state.get("messages", [])
    if not messages:
        return {}

    last_msg = messages[-1]
    tool_responses = []

    # Create a mapping of tool names to functions
    tool_map = {t.name: t for t in all_tools}

    # Build a RunnableConfig that carries user_context to the tool
    user_context = state.get("user_context")
    tool_config: RunnableConfig = {
        "configurable": {"user_context": user_context}
    }

    for call in last_msg.tool_calls:
        tool_name = call.get("name")
        args = call.get("args", {})
        tool_call_id = call.get("id")

        if tool_name in tool_map:
            try:
                # Execute the tool with user_context in config
                result = tool_map[tool_name].invoke(args, config=tool_config)

                # Create a ToolMessage with the result
                tool_msg = ToolMessage(
                    content=str(result), name=tool_name, tool_call_id=tool_call_id
                )
                tool_responses.append(tool_msg)
            except Exception as e:
                logger.error(
                    "Tool Execution Failed",
                    metadata={"tool": tool_name, "error": str(e)},
                )
                tool_responses.append(
                    ToolMessage(
                        content=f"Execution Error: {e!s}",
                        name=tool_name,
                        tool_call_id=tool_call_id,
                    )
                )

    return {"messages": tool_responses}

