"""Tool runner: execute the tool calls requested by the executor LLM.

Agent graph node that runs after an executor node whose last message has tool calls.
``tool_execution_node`` looks each call up in the registered ``all_tools`` by name and
invokes it with a ``RunnableConfig`` carrying ``user_context`` from the state, so branch
access control is enforced inside each tool. Each result becomes a ``ToolMessage``; a tool
exception is caught, logged and returned to the model as an ``Execution Error`` message
instead of failing the graph. A call to an unknown tool name is answered with an
``Execution Error`` message too, so every call has a reply.

State keys:
    - Reads: ``messages`` (last message tool calls), ``user_context``.
    - Writes: ``messages`` (appends one ``ToolMessage`` per executed call).

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.agent.tool_output``: ``limit_tool_output`` caps rows and characters of each result.
    - ``app.config``: ``MAX_TOOL_RESULT_ROWS``, ``MAX_TOOL_RESULT_CHARS`` and
      ``MAX_TOOL_CALLS_PER_TURN`` (calls beyond it are answered with a "NOT RUN" note).
    - ``app.tools``: ``all_tools`` registry of tool callables.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``langchain_core``: ``ToolMessage`` and ``RunnableConfig``.

Used by:
    - ``app.agent.graph``: node ``tool_execution_node``; next node is
      ``result_validator_node``.

Notes:
    - Tool arguments come from the LLM and are untrusted; validation lives in the tools and
      in the data layer behind them.
    - The tool exception text is sent back to the LLM, not to the user.
"""

from typing import Any

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.agent.tool_output import limit_tool_output
from app.config import get_settings
from app.logger.console import ConsoleLogger
from app.tools import all_tools

logger = ConsoleLogger(name="LangGraph_nodes")

NOT_RUN_PREFIX = "NOT RUN:"
NOT_RUN_MESSAGE = (
    NOT_RUN_PREFIX + " the limit of {limit} tool calls for this question was reached. "
    "Answer with the data already retrieved and tell the user what could not be fetched."
)
UNKNOWN_TOOL_MESSAGE = (
    "Execution Error: there is no tool named '{name}'. Use only the tools you were given."
)


def calls_run_this_turn(messages: list) -> int:
    """Tool calls that actually ran since the latest user question."""
    count = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, ToolMessage) and not str(message.content).startswith(NOT_RUN_PREFIX):
            count += 1
    return count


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
    settings = get_settings()
    calls_left = max(0, settings.MAX_TOOL_CALLS_PER_TURN - calls_run_this_turn(messages))

    # Build a RunnableConfig that carries user_context to the tool
    user_context = state.get("user_context")
    tool_config: RunnableConfig = {"configurable": {"user_context": user_context}}

    for call in last_msg.tool_calls:
        tool_name = call.get("name")
        args = call.get("args", {})
        tool_call_id = call.get("id")

        if tool_name not in tool_map:
            # Every call needs an answer, or the provider rejects the next request.
            logger.warning("Tool call to an unknown tool", metadata={"tool": tool_name})
            tool_responses.append(
                ToolMessage(
                    content=UNKNOWN_TOOL_MESSAGE.format(name=tool_name),
                    name=str(tool_name),
                    tool_call_id=tool_call_id,
                )
            )
            continue
        if calls_left <= 0:
            logger.warning(
                "Tool call skipped: per-question limit reached", metadata={"tool": tool_name}
            )
            tool_responses.append(
                ToolMessage(
                    content=NOT_RUN_MESSAGE.format(limit=settings.MAX_TOOL_CALLS_PER_TURN),
                    name=tool_name,
                    tool_call_id=tool_call_id,
                )
            )
            continue
        calls_left -= 1
        try:
            # Execute the tool with user_context in config
            result = tool_map[tool_name].invoke(args, config=tool_config)

            # Create a ToolMessage with the result
            tool_msg = ToolMessage(
                content=limit_tool_output(
                    str(result), settings.MAX_TOOL_RESULT_ROWS, settings.MAX_TOOL_RESULT_CHARS
                ),
                name=tool_name,
                tool_call_id=tool_call_id,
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
