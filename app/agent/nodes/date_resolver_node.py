from typing import Any
from langchain_core.messages import SystemMessage
from app.agent.state import AgentState
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import EXECUTOR_PROMPT_TEMPLATE
from app.tools.copomis_tools import get_date_info

logger = ConsoleLogger(name="LangGraph_nodes")

def date_resolver_node(state: AgentState) -> dict[str, Any]:
    """date_resolver specifically handles date_resolver queries using primary models."""
    messages = state.get("messages", [])
    
    sys_prompt = SystemMessage(content=EXECUTOR_PROMPT_TEMPLATE.format(node_name="date_resolver"))
    
    # Use Primary Model (since it's an executor)
    llm_service = LLMService()
    llm_service.bind_tools([get_date_info])
    
    response = llm_service.invoke([sys_prompt] + list(messages))
    
    return {"messages": [response]}
