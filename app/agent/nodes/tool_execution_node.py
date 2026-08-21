from typing import Any

from langchain_core.messages import ToolMessage

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.tools import all_tools

logger = ConsoleLogger(name="LangGraph_nodes")


def tool_execution_node(state: AgentState) -> dict[str, Any]:
    """Executes validated tool calls."""
    messages = state.get("messages", [])
    if not messages:
        return {}

    last_msg = messages[-1]
    tool_responses = []

    # Create a mapping of tool names to functions
    tool_map = {t.name: t for t in all_tools}

    for call in last_msg.tool_calls:
        tool_name = call.get("name")
        args = call.get("args", {})
        tool_call_id = call.get("id")

        if tool_name in tool_map:
            try:
                # Execute the tool
                result = tool_map[tool_name].invoke(args)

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
