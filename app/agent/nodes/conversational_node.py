"""Conversational fast path: canned replies to greetings, thanks and identity questions.

Agent graph node for route ``conversational_node``. No LLM or tool call is made.
``conversational_node`` inspects the lowercase ``user_input`` and answers with fixed text:
thank-you, what it can help with (listing the metrics of ``config/metrics.yaml``), identity
("who are you"), greeting, or a denial for any other chat that was routed here.

State keys:
    - Reads: ``user_input``.
    - Writes: ``messages`` (appends an ``AIMessage``) and ``final_output``.

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.metric_definitions``: ``get_metric_catalog`` (metric names for the capability reply).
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
from app.metric_definitions import get_metric_catalog
from app.prompts.conversational_prompts import (
    CONVERSATION_DENIAL,
    CONVERSATIONAL_GREETING,
    CONVERSATIONAL_IDENTITY,
    CONVERSATIONAL_THANK_YOU,
    build_capabilities_reply,
)

logger = ConsoleLogger(name="LangGraph_nodes")


THANKS_WORDS = ("thank", "thx", "appreciate")
CAPABILITY_PHRASES = (
    "what can you",
    "help me with",
    "how can you help",
    "what do you do",
    "what can i ask",
    "what questions can",
    "capabilit",
)
IDENTITY_PHRASES = ("who are you", "what are you", "your name")


def conversational_node(state: AgentState) -> dict[str, Any]:
    """Answer thanks, capability and identity questions and greetings with fixed text."""
    user_input = state.get("user_input", "").lower().strip()

    if any(word in user_input for word in THANKS_WORDS):
        response = CONVERSATIONAL_THANK_YOU
    elif any(phrase in user_input for phrase in CAPABILITY_PHRASES):
        response = build_capabilities_reply(get_metric_catalog().names)
    elif any(phrase in user_input for phrase in IDENTITY_PHRASES):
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
