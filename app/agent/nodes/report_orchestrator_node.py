from typing import Any

from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.agent.utils import format_branch_context, prune_messages
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.report_orchestrator_prompt import (
    get_report_orchestrator_prompt,
)
from app.tools.analytics_tools import generate_analytical_chart
from app.tools.copomis_tools import (
    get_account_info,
    get_balance_trend,
    get_date_info,
    get_metric_snapshot,
    get_ratio_snapshot,
)

logger = ConsoleLogger(name="LangGraph_nodes")


def _prepare_report_call(state: AgentState):
    messages = prune_messages(state.get("messages", []), num_turns=2)
    sys_prompt = SystemMessage(
        content=get_report_orchestrator_prompt()
        + format_branch_context(state.get("user_context"))
    )
    llm_service = LLMService()
    llm_service.bind_tools([
        get_metric_snapshot,
        get_ratio_snapshot,
        get_balance_trend,
        get_date_info,
        get_account_info,
        generate_analytical_chart,
    ])
    return llm_service, [sys_prompt] + list(messages)


def report_orchestrator_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """report_orchestrator specifically handles report queries using primary models (sync)."""
    llm_service, call_messages = _prepare_report_call(state)
    response = llm_service.invoke(call_messages, config=config)
    return {"messages": [response]}


async def async_report_orchestrator_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """report_orchestrator specifically handles report queries using primary models (async)."""
    llm_service, call_messages = _prepare_report_call(state)
    response = await llm_service.ainvoke(call_messages, config=config)
    return {"messages": [response]}
