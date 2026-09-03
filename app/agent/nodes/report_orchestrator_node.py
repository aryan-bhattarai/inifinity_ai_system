from typing import Any
from langchain_core.messages import SystemMessage
from app.agent.state import AgentState
from app.llm.service import LLMService
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import EXECUTOR_PROMPT_TEMPLATE
from app.tools.copomis_tools import get_metric_snapshot, get_ratio_snapshot, get_balance_trend

logger = ConsoleLogger(name="LangGraph_nodes")

def report_orchestrator_node(state: AgentState) -> dict[str, Any]:
    """report_orchestrator specifically handles report_orchestrator queries using primary models."""
    messages = state.get("messages", [])
    
    sys_prompt = SystemMessage(content=EXECUTOR_PROMPT_TEMPLATE.format(node_name="report_orchestrator"))
    
    # Use Primary Model (since it's an executor)
    llm_service = LLMService()
    llm_service.bind_tools([get_metric_snapshot, get_ratio_snapshot, get_balance_trend])
    
    response = llm_service.invoke([sys_prompt] + list(messages))
    
    return {"messages": [response]}
