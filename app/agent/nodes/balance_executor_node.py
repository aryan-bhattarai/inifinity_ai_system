"""Balance executor node for the ``balance_executor`` route (sync and async variants).

Agent graph node (LLM step). Calls the model through ``app.agent.executor_call`` with
``get_balance_prompt`` and ``BALANCE_TOOLS`` (account and head balances, metric totals, account
info, balance trend, date info, total balance, chart). That helper adds the branch scope and any
Nepali dates to the prompt and requires a tool call until data was fetched for the question.
The reply may contain tool calls; this node never executes them. The ``_prepare_*`` helper is
shared by the sync and async entry points.

State keys:
    - Reads: ``messages``, ``user_context``, ``user_input`` (via ``executor_call``).
    - Writes: ``messages`` (appends the single AI reply; the reducer is ``operator.add``).

Data flow: entered from ``intent_classifier_node`` (route ``balance_executor``, also the
default for unknown routes), from ``date_resolver_node`` and from
``result_validator_node`` after tool results.
Its output goes to ``tool_execution_node`` when the reply has tool calls, otherwise to
``grounding_check_node``.

Depends on:
    - ``app.agent.executor_call``: prompt assembly, tool binding, grounding and the call.
    - ``app.agent.state``: ``AgentState`` typing of the graph state.
    - ``app.prompts.balance_prompt``: system prompt text.
    - ``app.tools``: tool callables bound to the model (schemas only; run elsewhere).
    - ``langchain_core``: ``RunnableConfig``.

Used by:
    - ``app.agent.graph``: registers the sync and async functions in one ``RunnableLambda``.

Notes:
    - The LLM output is untrusted; tool arguments are validated by the tools themselves.
    - Branch enforcement relies on ``tool_execution_node`` passing ``user_context`` to tools.
"""

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agent.executor_call import (
    ExecutorCall,
    arun_executor,
    prepare_executor_call,
    run_executor,
)
from app.agent.state import AgentState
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

BALANCE_TOOLS = (
    get_account_balance,
    get_head_breakdown,
    get_metric_totals,
    get_account_info,
    get_balance_trend,
    get_date_info,
    get_total_balance,
    generate_analytical_chart,
)


def _prepare_balance_call(state: AgentState) -> ExecutorCall:
    """The model call of this step: balance prompt and tools."""
    return prepare_executor_call(state, get_balance_prompt(), BALANCE_TOOLS)


def balance_executor_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """balance_executor specifically handles balance queries using primary models (sync)."""
    return run_executor(_prepare_balance_call(state), config)


async def async_balance_executor_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """balance_executor specifically handles balance queries using primary models (async)."""
    return await arun_executor(_prepare_balance_call(state), config)
