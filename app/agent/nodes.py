import json
from typing import Dict, Any, List
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, ToolMessage
from langgraph.graph import END

from app.agent.state import AgentState
from app.security.pii import PIIDetector
from app.security.sanitizer import InputSanitizer
from app.validator.llm_output_validator import OutputValidator
from app.llm.service import LLMService
from app.llm.middleware import before_model, after_model

from app.tools import all_tools
from app.tools.sql_tools import sql_tools
from app.validator.tool_args_validator import SchemaValidator
from app.validator.sql_security_validator import SQLSecurityValidator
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
    (Deprecated) Security is now handled via @before_model decorator on llm_reasoner_node.
    """
    return {}

def semantic_cache_node(state: AgentState) -> Dict[str, Any]:
    """
    (Future Feature)
    Checks Redis for exact query matches to bypass LLM.
    """
    return {}

@before_model
@after_model
def llm_reasoner_node(state: AgentState) -> Dict[str, Any]:
    """
    The brain. Analyzes the sanitized query and decides which tools to call.
    Decorated to automatically run security before execution and validation after.
    """
    llm_service = LLMService()
    # Dashboard tools (preferred) + SQL fallback tools
    tools = all_tools
    llm_service.bind_tools(tools)
    
    messages = state.get("messages", [])
    
    # --- SYSTEM PROMPT INJECTION ---
    sys_prompt = SystemMessage(
        content=(
            "You are a professional Enterprise Data Analyst for a financial institution. "
            "You have access to structured dashboard tools and a SQL fallback for analyzing branch-level financial data.\n\n"
            
            "CONVERSATION VS. ANALYSIS:\n"
            "- If the user engages in normal conversation, greetings, or asks general questions unrelated to the database, reply naturally and directly without using any tools.\n"
            "- If the user asks a question requiring data analysis or database lookups, you MUST use the provided tools to fulfill the request.\n\n"
            
            "TOOL PRIORITY (When data is needed):\n"
            "1. ALWAYS try the structured dashboard tools FIRST (get_monthly_flow_data, get_monthly_stock_data, "
            "get_current_snapshot, get_daily_snapshot, get_ytd_flow_data, get_monthly_stock_changes, get_data_coverage). "
            "These are pre-validated, safe, and optimized.\n"
            "2. Call 'get_data_coverage' if you are unsure what branches or date ranges exist.\n"
            "3. ONLY use 'execute_read_only_sql' as a LAST RESORT for complex analytical queries "
            "that the structured tools cannot answer. If using raw SQL, call 'get_database_schema' first.\n\n"
            
            "DATA SEMANTICS (CRITICAL — violating these rules produces WRONG answers):\n"
            "- STOCK data (member counts, loan outstanding, deposits) = point-in-time. "
            "NEVER sum stock values across time periods. Use the latest period for 'current' questions.\n"
            "- FLOW data (disbursement, recovery, NPL, profit/loss) = period totals. "
            "You CAN sum flow values across months for multi-month totals.\n"
            "- Check IS_MONTH_COMPLETE before including the latest month in trend comparisons.\n"
            "- MONTH_CODE uses the Nepali calendar (Bikram Sambat) in YYYY/MM format. "
            "Fiscal year runs from month 04 (Shrawan) to 03 (Ashad).\n"
            "- Dates in daily data use the English (Gregorian) calendar in YYYY-MM-DD format.\n\n"
            
            "Maintain a professional, analytical tone. Provide concise insights with context."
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
    Validates tool arguments generated by the LLM. 
    If the tool is a SQL query, it runs it through the SQLSecurityValidator AST to enforce safety and transpilation.
    """
    messages = state.get("messages", [])
    if not messages:
        return {}
        
    last_msg = messages[-1]
    if not hasattr(last_msg, "tool_calls") or not last_msg.tool_calls:
        return {}
        
    validator = SchemaValidator()
    sql_validator = SQLSecurityValidator()
    
    validated_calls = []
    tool_map = {t.name: t for t in all_tools}
    
    for call in last_msg.tool_calls:
        tool_name = call.get("name")
        args = call.get("args", {})
        
        # 1. Structural schema validation
        if tool_name not in tool_map:
            return {
                "messages": [ToolMessage(
                    content=f"Error: Tool '{tool_name}' does not exist.",
                    name=tool_name,
                    tool_call_id=call.get("id")
                )],
                "tool_retries": state.get("tool_retries", 0) + 1
            }
            
        schema_model = tool_map[tool_name].args_schema
        if schema_model:
            from app.validator.tool_args_validator import SchemaValidationException
            try:
                SchemaValidator.validate_tool_input(args, schema_model)
            except SchemaValidationException as e:
                logger.error(f"Tool Schema Validation failed for {tool_name}", metadata={"error": str(e)})
                return {
                    "messages": [ToolMessage(
                        content=f"Schema Validation Error: {str(e)}. Please fix the arguments.",
                        name=tool_name,
                        tool_call_id=call.get("id")
                    )],
                    "tool_retries": state.get("tool_retries", 0) + 1
                }
            
        # 2. SQL AST Validation (if tool executes SQL)
        if tool_name == "execute_read_only_sql":
            try:
                raw_sql = args.get("query", "")
                secure_transpiled_sql = sql_validator.validate_and_secure_query(raw_sql)
                # Overwrite the argument with the safe, transpired SQL
                args["query"] = secure_transpiled_sql
            except ValueError as e:
                # Catch AST violations (e.g. DROP TABLE, missing LIMIT, Syntax error)
                return {
                    "messages": [ToolMessage(
                        content=str(e),
                        name=tool_name,
                        tool_call_id=call.get("id")
                    )],
                    "tool_retries": state.get("tool_retries", 0) + 1
                }
                
        validated_calls.append({
            "name": tool_name,
            "args": args,
            "id": call.get("id")
        })
        
    # Overwrite the LLM's tool calls with our validated/transpiled ones
    last_msg.tool_calls = validated_calls

    return {"tool_retries": 0}

def tool_execution_node(state: AgentState) -> Dict[str, Any]:
    """Executes validated tool calls."""
    messages = state.get("messages", [])
    if not messages:
        return {}
        
    last_msg = messages[-1]
    tool_responses = []
    
    # Create a mapping of tool names to functions
    tool_map = {t.name: t for t in all_tools}
    
    for call in last_msg.tool_calls:
        tool_name = call.get("name")
        args = call.get("args", {})
        tool_call_id = call.get("id")
        
        if tool_name in tool_map:
            try:
                # Execute the tool
                result = tool_map[tool_name].invoke(args)
                
                # Create a ToolMessage with the result
                tool_msg = ToolMessage(
                    content=str(result),
                    name=tool_name,
                    tool_call_id=tool_call_id
                )
                tool_responses.append(tool_msg)
            except Exception as e:
                logger.error(f"Tool Execution Failed", metadata={"tool": tool_name, "error": str(e)})
                tool_responses.append(ToolMessage(
                    content=f"Execution Error: {str(e)}",
                    name=tool_name,
                    tool_call_id=tool_call_id
                ))
    
    return {"messages": tool_responses}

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
    (Deprecated) Output sanitization is now handled via @after_model decorator on llm_reasoner_node.
    """
    messages = state.get("messages", [])
    if not messages:
        return {"final_output": ""}
        
    last_msg = messages[-1]
    return {"final_output": last_msg.content}

def graceful_fallback_node(state: AgentState) -> Dict[str, Any]:
    """
    Catches excessive tool retries or complete failures.
    """
    error_msg = "I'm sorry, I encountered a technical issue while fetching that data. Please try again."
    return {"final_output": error_msg}
