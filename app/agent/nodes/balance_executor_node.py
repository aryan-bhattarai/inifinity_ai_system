from typing import Any
from langchain_core.messages import SystemMessage
from app.agent.state import AgentState
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import EXECUTOR_PROMPT_TEMPLATE
from app.tools.copomis_tools import get_metric_snapshot

logger = ConsoleLogger(name="LangGraph_nodes")

def balance_executor_node(state: AgentState) -> dict[str, Any]:
    """balance_executor specifically handles balance_executor queries using primary models."""
    messages = state.get("messages", [])
    
    sys_prompt = SystemMessage(content=EXECUTOR_PROMPT_TEMPLATE.format(node_name="balance_executor"))
    
    # Use Primary Model (since it's an executor)
    llm_service = LLMService()
    llm_service.bind_tools([get_metric_snapshot])
    
    response = llm_service.invoke([sys_prompt] + list(messages))
    
    return {"messages": [response]}
