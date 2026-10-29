"""Balance executor node for the ``balance_executor`` route (sync and async variants).

Agent graph node (LLM step). Builds the system prompt from ``get_balance_prompt`` plus the caller's
branch context, binds the tools (metric snapshot, balance trend, date info, account info, chart),
and asks the primary LLM (via ``LLMService``, which handles provider fallback) for the next
message. The reply may contain tool calls; this node never executes them. The ``_prepare_*``
helper is shared by the sync and async entry points.

State keys:
    - Reads: ``messages`` (pruned to the last 2 human turns), ``user_context`` (branch scope
      appended to the system prompt).
    - Writes: ``messages`` (appends the single AI reply; the reducer is ``operator.add``).

Data flow: entered from ``intent_classifier_node`` (route ``balance_executor``, also the
default for unknown routes), from ``date_resolver_node`` and from
``result_validator_node`` after tool results.
Its output goes to ``tool_execution_node`` when the reply has tool calls, otherwise to
``response_tagger_node``.

Depends on:
    - ``app.agent.state``: ``AgentState`` typing of the graph state.
    - ``app.agent.utils``: ``prune_messages`` and ``format_branch_context``.
    - ``app.llm.service``: ``LLMService`` provider-agnostic invoke/ainvoke with fallback.
    - ``app.prompts.balance_prompt``: system prompt text.
    - ``app.tools``: tool callables bound to the model (schemas only; run elsewhere).
    - ``langchain_core``: message and ``RunnableConfig`` types.

Used by:
    - ``app.agent.graph``: registers the sync and async functions in one ``RunnableLambda``.

Notes:
    - The LLM output is untrusted; tool arguments are validated by the tools themselves.
    - Branch enforcement relies on ``tool_execution_node`` passing ``user_context`` to tools.
"""

from typing import Any

from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.agent.utils import format_branch_context, prune_messages
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.balance_prompt import get_balance_prompt
from app.tools.analytics_tools import generate_analytical_chart
from app.tools.copomis_tools import (
    get_account_info,
    get_balance_trend,
    get_date_info,
    get_total_balance,
)
from app.tools.summary_tools import (
    get_account_balance,
    get_head_breakdown,
    get_metric_totals,
)

logger = ConsoleLogger(name="LangGraph_nodes")


def _prepare_balance_call(state: AgentState):
    """Build the bound ``LLMService`` and the message list (system prompt + pruned history)."""
    messages = prune_messages(state.get("messages", []), num_turns=2)
    sys_prompt = SystemMessage(
        content=get_balance_prompt() + format_branch_context(state.get("user_context"))
    )
    llm_service = LLMService()
    llm_service.bind_tools(
        [
            get_account_balance,
            get_head_breakdown,
            get_metric_totals,
            get_account_info,
            get_balance_trend,
            get_date_info,
            get_total_balance,
            generate_analytical_chart,
        ]
    )
    return llm_service, [sys_prompt] + list(messages)


def balance_executor_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """balance_executor specifically handles balance queries using primary models (sync)."""
    llm_service, call_messages = _prepare_balance_call(state)
    response = llm_service.invoke(call_messages, config=config)
    return {"messages": [response]}


async def async_balance_executor_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """balance_executor specifically handles balance queries using primary models (async)."""
    llm_service, call_messages = _prepare_balance_call(state)
    response = await llm_service.ainvoke(call_messages, config=config)
    return {"messages": [response]}
