import operator
from typing import Annotated, Sequence, TypedDict, Any, Dict, List
from langchain_core.messages import BaseMessage

class AgentState(TypedDict):
    """
    Represents the state of our LangGraph agent as it moves through the nodes.
    """
    # The conversational history and internal scratchpad
    messages: Annotated[Sequence[BaseMessage], operator.add]
    # The initial raw input from the user (before graph starts)
    user_input: str
    
    # The original sanitized user query
    user_query: str
    
    # Counter to track how many times the LLM has retried tool calls
    tool_retries: int
    
    # Future: Processed data for KPIs, trends, etc.
    analytics_payload: Dict[str, Any]
    
    # Future: Configuration JSON for UI rendering (e.g. Chart.js)
    visualization_payload: Dict[str, Any]
    
    # The final sanitized output string ready for the user
    final_output: str
    
    # Optional context or compressed data from API responses
    context: str
    
    # State control flag to force LLM to use the SQL tool
    requires_sql_query: bool
