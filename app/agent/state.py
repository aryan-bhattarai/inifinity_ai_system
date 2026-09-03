import operator
from collections.abc import Sequence
from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage


class AgentState(TypedDict):
    """State for the COPOMIS analytical agent graph."""

    # Conversation history
    messages: Annotated[Sequence[BaseMessage], operator.add]

    # Raw user input
    user_input: str

    # Intent classification (set by intent_classifier_node)
    intent: str
    category: str
    subcategory: str
    route: str
    required_metrics: list[str]
    time_dimension: str
    is_answerable: bool

    # Execution tracking
    tool_retries: int

    # Response classification tag (set by response_tagger_node)
    query_tag: dict[str, Any]

    # Final output
    final_output: str

    # Security
    security_violation: str
