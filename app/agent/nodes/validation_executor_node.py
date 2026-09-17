from typing import Any
from langchain_core.messages import SystemMessage
from app.agent.state import AgentState
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import get_executor_prompt
from app.tools.copomis_tools import get_metric_snapshot, get_date_info, get_account_info

logger = ConsoleLogger(name="LangGraph_nodes")

def validation_executor_node(state: AgentState) -> dict[str, Any]:
    """validation_executor specifically handles validation_executor queries using primary models."""
    messages = state.get("messages", [])
    
    sys_prompt = SystemMessage(content=get_executor_prompt("validation_executor"))
    
    # Use Primary Model (since it's an executor)
    llm_service = LLMService()
    llm_service.bind_tools([get_metric_snapshot, get_date_info, get_account_info])
    
    response = llm_service.invoke([sys_prompt] + list(messages))
    
    return {"messages": [response]}
