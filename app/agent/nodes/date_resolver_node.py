from typing import Any

from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.agent.utils import format_branch_context, prune_messages
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.date_resolver_prompt import get_date_resolver_prompt
from app.tools.copomis_tools import get_date_info

logger = ConsoleLogger(name="LangGraph_nodes")


def _prepare_date_resolver_call(state: AgentState):
    messages = prune_messages(state.get("messages", []), num_turns=2)
    sys_prompt = SystemMessage(
        content=get_date_resolver_prompt()
        + format_branch_context(state.get("user_context"))
    )
    llm_service = LLMService()
    llm_service.bind_tools([get_date_info])
    return llm_service, [sys_prompt] + list(messages)


def date_resolver_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """date_resolver specifically handles date resolver queries using primary models (sync)."""
    llm_service, call_messages = _prepare_date_resolver_call(state)
    response = llm_service.invoke(call_messages, config=config)
    return {"messages": [response]}


async def async_date_resolver_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """date_resolver specifically handles date resolver queries using primary models (async)."""
    llm_service, call_messages = _prepare_date_resolver_call(state)
    response = await llm_service.ainvoke(call_messages, config=config)
    return {"messages": [response]}
