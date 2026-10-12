import operator
from collections.abc import Sequence
from typing import Annotated, Any, TypedDict
from langchain_core.messages import BaseMessage

class AgentState(TypedDict):
    """State for the COPOMIS analytical agent graph."""
    messages: Annotated[Sequence[BaseMessage], operator.add]
    user_input: str

    intent: str
    category: str
    subcategory: str
    route: str
    required_metrics: list[str]
    time_dimension: str
    is_answerable: bool
    suggested_chart: str
    chart_base64: str

    tool_retries: int
    total_tool_calls: int
    query_tag: dict[str, Any]
    final_output: str
    security_violation: str

    # Branch access control - injected at graph entry, used by all tools
    user_context: dict[str, Any]  # {user_id, full_name, allowed_branches}
