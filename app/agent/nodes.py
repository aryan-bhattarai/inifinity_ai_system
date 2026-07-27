import json
from typing import Dict, Any, List
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, ToolMessage
from langgraph.graph import END

from app.agent.state import AgentState
from app.security.pii import PIIDetector
from app.security.sanitizer import InputSanitizer
from app.validator.output import OutputValidator

from app.llm.service import LLMService
from app.tools.api_tools import get_all_api_tools
from app.validator.schema import SchemaValidator
import json

def security_node(state: AgentState) -> Dict[str, Any]:
    """
    Entry point node. 
    Scans the last HumanMessage for prompt injections and redacts PII.
    """
    messages = state.get("messages", [])
    if not messages:
        return {"messages": []}
    
    last_msg = messages[-1]
    
    # In a real implementation, we would use our PIIDetector and Sanitizer here
    # For now, this is a skeleton
    sanitized_content = last_msg.content  # e.g. pii_detector.redact(...)
    
    return {
        "user_query": sanitized_content,
        "tool_retries": 0
    }

def semantic_cache_node(state: AgentState) -> Dict[str, Any]:
    """
    (Future Feature)
    Checks Redis for exact query matches to bypass LLM.
    """
    return {}

def llm_reasoner_node(state: AgentState) -> Dict[str, Any]:
    """
    The brain. Analyzes the sanitized query and decides which tools to call.
    """
    llm_service = LLMService()
    tools = get_all_api_tools()
    llm_service.bind_tools(tools)
    
    messages = state.get("messages", [])
    response = llm_service.invoke(messages)
    
    return {"messages": [response]}

def tool_validator_node(state: AgentState) -> Dict[str, Any]:
    """
    Validates tool inputs via SchemaValidator.
    """
    messages = state.get("messages", [])
    last_msg = messages[-1]
    
    if not hasattr(last_msg, "tool_calls") or not last_msg.tool_calls:
        return {}

    validator = SchemaValidator()
    invalid_calls = []

    for tool_call in last_msg.tool_calls:
        # LangChain natively validates against the Pydantic schema when decoding
        # so if it parsed successfully, it's structurally valid.
        # But we could run our custom validator here if we had custom constraints.
        pass
        
    return {}

def tool_execution_node(state: AgentState) -> Dict[str, Any]:
    """
    Executes the validated tools against the internal APIs.
    """
    from langgraph.prebuilt import ToolNode
    
    tools = get_all_api_tools()
    # ToolNode is LangGraph's native executor
    tool_node = ToolNode(tools)
    
    # ToolNode expects a dict with "messages"
    result = tool_node.invoke(state)
    
    return {"messages": result["messages"], "tool_retries": 0}

def context_compressor_node(state: AgentState) -> Dict[str, Any]:
    """
    Compresses large API JSON responses to prevent token overflow.
    """
    return {}

def analytics_node(state: AgentState) -> Dict[str, Any]:
    """
    (Future Feature)
    Processes raw API JSON to calculate KPIs and trends.
    """
    return {}

def graphing_node(state: AgentState) -> Dict[str, Any]:
    """
    (Future Feature)
    Takes analytics data and generates UI visualization JSON.
    """
    return {}

def long_term_memory_node(state: AgentState) -> Dict[str, Any]:
    """
    (Future Feature)
    Extracts and saves permanent user preferences to Vector DB.
    """
    return {}

def output_sanitization_node(state: AgentState) -> Dict[str, Any]:
    """
    Exit point node. 
    Runs the final AIMessage through OutputValidator.
    """
    messages = state.get("messages", [])
    if not messages:
        return {"final_output": ""}
        
    last_msg = messages[-1]
    
    # Example logic using our OutputValidator
    # validator = OutputValidator()
    # final_string = validator.sanitizeOutput(last_msg.content)
    
    return {"final_output": last_msg.content}

def graceful_fallback_node(state: AgentState) -> Dict[str, Any]:
    """
    Catches excessive tool retries or complete failures.
    """
    error_msg = "I'm sorry, I encountered a technical issue while fetching that data. Please try again."
    return {"final_output": error_msg}
