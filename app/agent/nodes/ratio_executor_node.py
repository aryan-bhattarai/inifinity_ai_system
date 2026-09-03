from typing import Any
from langchain_core.messages import SystemMessage
from app.agent.state import AgentState
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import EXECUTOR_PROMPT_TEMPLATE
from app.tools.copomis_tools import get_ratio_snapshot

logger = ConsoleLogger(name="LangGraph_nodes")

def ratio_executor_node(state: AgentState) -> dict[str, Any]:
    """ratio_executor specifically handles ratio_executor queries using primary models."""
    messages = state.get("messages", [])
    
    sys_prompt = SystemMessage(content=EXECUTOR_PROMPT_TEMPLATE.format(node_name="ratio_executor"))
    
    # Use Primary Model (since it's an executor)
    llm_service = LLMService()
    llm_service.bind_tools([get_ratio_snapshot])
    
    response = llm_service.invoke([sys_prompt] + list(messages))
    
    return {"messages": [response]}
