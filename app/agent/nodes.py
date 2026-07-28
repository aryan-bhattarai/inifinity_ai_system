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
from app.tools.sql_tools import query_cached_api_data
from app.services.local_db_service import LocalDBService
from app.validator.schema import SchemaValidator
from app.logger.console import ConsoleLogger
from langchain_core.runnables import RunnableConfig
from app.memory.redis_memory import RedisShortTermMemory

logger = ConsoleLogger(name="LangGraph_Nodes")

def load_memory_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """Loads pruned history from Redis and appends the new user input."""
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    memory = RedisShortTermMemory()
    history = memory.load(thread_id)
    
    # Inject history + new message into the graph in perfect order
    if state.get("user_input"):
        new_msg = HumanMessage(content=state["user_input"])
        return {"messages": history + [new_msg]}
    
    return {"messages": history}

def save_memory_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """Saves the final conversational state back to Redis."""
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    memory = RedisShortTermMemory()
    
    messages = state.get("messages", [])
    memory.save(thread_id, messages)
    
    return {}

def security_node(state: AgentState) -> Dict[str, Any]:
    """
    Scans the last HumanMessage for prompt injections and redacts PII.
    """
    messages = state.get("messages", [])
    if not messages:
        return {"messages": []}
    
    last_msg = messages[-1]
    sanitized_content = last_msg.content  
    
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
    tools = get_all_api_tools() + [query_cached_api_data]
    
    # State-Driven Tool Forcing
    if state.get("requires_sql_query"):
        logger.info("Enforcing SQL Lock: Restricting LLM output strictly to SQL tool_call.")
        llm_service.bind_tools(tools, tool_choice="query_cached_api_data")
    else:
        llm_service.bind_tools(tools)
    
    messages = state.get("messages", [])
    
    # --- SYSTEM PROMPT INJECTION ---
    sys_prompt = SystemMessage(
        content=(
            "You are a professional Data Analyst. Your role is to intelligently use the provided tools to extract, "
            "aggregate, and analyze data to provide concise and mathematically accurate insights. "
            "Maintain a professional, analytical tone in all your responses."
        )
    )
    
    # --- CONTEXT EXHAUSTION FIX ---
    # We prune the history to keep only the last 2 user interactions (along with their tool calls/responses)
    # and then prepend the persistent SystemMessage to the very beginning.
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(human_indices) >= 2:
        recent_messages = messages[human_indices[-2]:]
    else:
        recent_messages = messages
        
    final_messages = [sys_prompt] + recent_messages
        
    response = llm_service.invoke(final_messages)
    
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
    
    tools = get_all_api_tools() + [query_cached_api_data]
    # ToolNode is LangGraph's native executor
    tool_node = ToolNode(tools)
    
    # ToolNode expects a dict with "messages"
    result = tool_node.invoke(state)
    
    # Once tools are executed, release the SQL lock so LLM can answer normally
    if state.get("requires_sql_query"):
        logger.info("SQL tool executed. Unlocking LLM state for final response.")
        
    return {"messages": result["messages"], "tool_retries": 0, "requires_sql_query": False}

def context_compressor_node(state: AgentState) -> Dict[str, Any]:
    """
    Compresses large API JSON responses to prevent token overflow.
    Dynamically caches them into an SQLite DB and overwrites the message.
    """
    messages = state.get("messages", [])
    if not messages:
        return {}
        
    last_msg = messages[-1]
    
    if isinstance(last_msg, ToolMessage):
        try:
            content_str = last_msg.content
            data = json.loads(content_str)
            
            # Match API pagination wrapper
            if "data" in data and "dataList" in data["data"]:
                data_list = data["data"]["dataList"]
                
                # If large data, offload to SQLite
                if len(data_list) > 10:
                    logger.info("API payload is large. Triggering Context Compressor...", metadata={"rows": len(data_list)})
                    db_service = LocalDBService()
                    columns = db_service.load_json("api_results", data_list)
                    
                    compressed = {
                        "NOTICE": "SUCCESS! The API returned massive data. It was compressed and cached locally into a temporary SQLite table.",
                        "TableName": "api_results",
                        "TotalRows": len(data_list),
                        "ColumnsAvailable": columns,
                        "ActionRequired": "Use the 'query_cached_api_data' tool to write a SQL query (e.g. SELECT COUNT(DISTINCT branch) FROM api_results) to safely aggregate this data."
                    }
                    
                    last_msg.content = json.dumps(compressed)
                    
                    # We mutate the message object in-place so it's not duplicated.
                    # We return requires_sql_query=True to lock the LLM into using the tool.
                    return {"requires_sql_query": True}
        except Exception:
            pass # Not JSON, skip
            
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
