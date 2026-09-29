from typing import Any
from langchain_core.messages import SystemMessage
from app.agent.state import AgentState
from app.agent.utils import prune_messages
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.balance_prompt import get_balance_prompt
from app.tools.copomis_tools import get_metric_snapshot, get_date_info, get_account_info, get_balance_trend

logger = ConsoleLogger(name="LangGraph_nodes")

def balance_executor_node(state: AgentState) -> dict[str, Any]:
    """balance_executor specifically handles balance_executor queries using primary models."""
    messages = prune_messages(state.get("messages", []), num_turns=2)
    
    sys_prompt = SystemMessage(content=get_balance_prompt())
    
    # Use Primary Model (since it's an executor)
    llm_service = LLMService()
    llm_service.bind_tools([get_metric_snapshot, get_balance_trend, get_date_info, get_account_info])
    
    response = llm_service.invoke([sys_prompt] + list(messages))
    
    return {"messages": [response]}
