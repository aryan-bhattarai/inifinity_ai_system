"""Conversational fast path: canned replies to greetings, thanks and identity questions.

Agent graph node for route ``conversational_node``. No LLM or tool call is made.
``conversational_node`` inspects the lowercase ``user_input`` and answers with a fixed
constant: thank-you, identity ("who are you"), greeting, or a denial for any other chat that
was routed here.

State keys:
    - Reads: ``user_input``.
    - Writes: ``messages`` (appends an ``AIMessage``) and ``final_output``.

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.prompts.conversational_prompts``: the fixed reply texts.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``langchain_core``: ``AIMessage``.

Used by:
    - ``app.agent.graph``: node ``conversational_node``; next node is
      ``response_tagger_node``.
"""

import re
from typing import Any

from langchain_core.messages import AIMessage

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.prompts.conversational_prompts import (
    CONVERSATION_DENIAL,
    CONVERSATIONAL_GREETING,
    CONVERSATIONAL_IDENTITY,
    CONVERSATIONAL_THANK_YOU,
)

logger = ConsoleLogger(name="LangGraph_nodes")


def conversational_node(state: AgentState) -> dict[str, Any]:
    """Answer thanks, identity questions and greetings with fixed text (no LLM call)."""
    user_input = state.get("user_input", "").lower().strip()

    if any(word in user_input for word in ["thank", "thx", "appreciate"]):
        response = CONVERSATIONAL_THANK_YOU
    elif any(
        phrase in user_input
        for phrase in ["who are you", "what are you", "what can you do", "your name"]
    ):
        response = CONVERSATIONAL_IDENTITY
    elif re.match(
        r"^(hi|hello|hey|greetings|good morning|good afternoon|good evening)\b", user_input
    ) or user_input in ["hi", "hello", "hey"]:
        response = CONVERSATIONAL_GREETING
    else:
        # If it routed here but isn't a greeting or thank you, it's an out-of-bounds chat
        response = CONVERSATION_DENIAL

    logger.info("Conversational fast-path activated")
    msg = AIMessage(content=response)
    return {
        "messages": [msg],
        "final_output": response,
    }
