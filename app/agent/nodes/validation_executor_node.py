"""Validation executor node for the ``validation_executor`` route (sync and async variants).

Agent graph node (LLM step). Calls the model through ``app.agent.executor_call`` with
``get_validation_prompt`` and ``VALIDATION_TOOLS`` (data coverage, reconciliation, head
breakdown, metric totals, account info, date info). That helper adds the branch scope and any
Nepali dates to the prompt and requires a tool call until data was fetched for the question.
The reply may contain tool calls; this node never executes them. The ``_prepare_*`` helper is
shared by the sync and async entry points.

State keys:
    - Reads: ``messages``, ``user_context``, ``user_input`` (via ``executor_call``).
    - Writes: ``messages`` (appends the single AI reply; the reducer is ``operator.add``).

Data flow: entered from ``intent_classifier_node`` (route ``validation_executor``), from
``date_resolver_node`` and from ``result_validator_node`` after tool results.
Its output goes to ``tool_execution_node`` when the reply has tool calls, otherwise to
``grounding_check_node``.

Depends on:
    - ``app.agent.executor_call``: prompt assembly, tool binding, grounding and the call.
    - ``app.agent.state``: ``AgentState`` typing of the graph state.
    - ``app.prompts.validation_prompt``: system prompt text.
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
from app.prompts.validation_prompt import get_validation_prompt
from app.tools.copomis_tools import (
    get_account_info,
    get_date_info,
)
from app.tools.summary_tools import (
    check_data_coverage,
    check_reconciliation,
    get_head_breakdown,
    get_metric_totals,
)

VALIDATION_TOOLS = (
    check_data_coverage,
    check_reconciliation,
    get_head_breakdown,
    get_metric_totals,
    get_account_info,
    get_date_info,
)


def _prepare_validation_call(state: AgentState) -> ExecutorCall:
    """The model call of this step: validation prompt and tools."""
    return prepare_executor_call(state, get_validation_prompt(), VALIDATION_TOOLS)


def validation_executor_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """validation_executor specifically handles validation queries using primary models (sync)."""
    return run_executor(_prepare_validation_call(state), config)


async def async_validation_executor_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """validation_executor specifically handles validation queries using primary models (async)."""
    return await arun_executor(_prepare_validation_call(state), config)
