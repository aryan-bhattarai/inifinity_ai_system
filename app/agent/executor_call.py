"""The one way an executor node calls its model: prompt, tools, grounding and timeout.

Agent graph helper shared by the data executors (balance, ratio, trend, anomaly, comparison,
validation, report orchestrator). ``prepare_executor_call`` builds the system prompt (the
executor's own prompt, the caller's branch scope and any Nepali dates of the question), prunes
the history, binds the executor's tools to an ``LLMService`` and decides the call options:
until the current question has data evidence, a tool call is required
(``app.agent.grounding.tool_call_options``), so the model cannot answer from memory.
``run_executor`` and ``arun_executor`` make the call and return the state update.

Depends on:
    - ``app.agent.date_hint``: ``format_date_hint``.
    - ``app.agent.grounding``: ``tool_call_options``.
    - ``app.agent.state``: ``AgentState``.
    - ``app.agent.utils``: ``prune_messages`` and ``format_branch_context``.
    - ``app.llm.service``: ``LLMService`` (provider failover, timeouts).
    - ``langchain_core``: message and ``RunnableConfig`` types.

Used by:
    - ``app.agent.nodes`` executor modules.
    - ``tests/test_summary_tools.py`` (bound tools), ``tests/test_grounding.py``.

Notes:
    - The node never runs the tool calls; ``tool_execution_node`` does, with branch checks.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from app.agent.date_hint import format_date_hint
from app.agent.grounding import tool_call_options
from app.agent.state import AgentState
from app.agent.utils import format_branch_context, prune_messages
from app.llm.service import LLMService

HISTORY_TURNS = 2  # user questions (with their tool results) kept in an executor's prompt


@dataclass(frozen=True)
class ExecutorCall:
    """A prepared model call: the bound service, the messages and the extra call options."""

    llm_service: LLMService
    messages: list[BaseMessage]
    options: dict[str, Any] = field(default_factory=dict)


def prepare_executor_call(
    state: AgentState,
    system_prompt: str,
    tools: Sequence[Any],
    primary_timeout: float | None = None,
) -> ExecutorCall:
    """Builds the call of one executor step from the state, its prompt and its tools."""
    history = state.get("messages", [])
    system = SystemMessage(
        content=system_prompt
        + format_branch_context(state.get("user_context"))
        + format_date_hint(state.get("user_input", ""))
    )
    llm_service = LLMService(primary_timeout=primary_timeout)
    llm_service.bind_tools(list(tools))
    return ExecutorCall(
        llm_service=llm_service,
        messages=[system, *prune_messages(history, num_turns=HISTORY_TURNS)],
        options=tool_call_options(history),
    )


def run_executor(call: ExecutorCall, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Makes the call (sync) and returns the state update with the model's reply."""
    response = call.llm_service.invoke(call.messages, config=config, **call.options)
    return {"messages": [response]}


async def arun_executor(call: ExecutorCall, config: RunnableConfig | None = None) -> dict[str, Any]:
    """Makes the call (async) and returns the state update with the model's reply."""
    response = await call.llm_service.ainvoke(call.messages, config=config, **call.options)
    return {"messages": [response]}
