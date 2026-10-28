# --- Proxy Imports for Node Compatibility ---
# The graph nodes import these names from here. They are re-exports, so they are listed in
# __all__ and linters must not remove them as unused.
"""Compatibility re-exports of prompt names plus the main agent prompt.

Agent graph prompt layer. Graph nodes import prompt names from this module. It re-exports
``get_classifier_prompt``, the conversational replies and the schema rule blocks (all
listed in ``__all__`` so linters keep them) and defines ``MAIN_AGENT_PROMPT``, a general
data analyst prompt built from the shared blocks.

Depends on:
    - ``app.prompts.classifier_prompt``: ``get_classifier_prompt``.
    - ``app.prompts.conversational_prompts``: canned replies.
    - ``app.prompts.schema_context``: shared rule blocks.

Used by:
    - ``app.agent.nodes.intent_classifier_node``: imports ``get_classifier_prompt``.
    - No other direct importers were found for ``MAIN_AGENT_PROMPT``.

Notes:
    - Do not remove the re-exports; nodes rely on these names.
"""

from app.prompts.classifier_prompt import get_classifier_prompt
from app.prompts.conversational_prompts import (
    CONVERSATION_DENIAL,
    CONVERSATIONAL_GREETING,
    CONVERSATIONAL_IDENTITY,
    CONVERSATIONAL_THANK_YOU,
)
from app.prompts.schema_context import (
    CONTEXT_HANDLING_RULES,
    EXECUTOR_BASE_RULES,
    NEPAL_CALENDAR_RULES,
    SUPPORTED_METRICS,
)

__all__ = [
    "CONTEXT_HANDLING_RULES",
    "CONVERSATIONAL_GREETING",
    "CONVERSATIONAL_IDENTITY",
    "CONVERSATIONAL_THANK_YOU",
    "CONVERSATION_DENIAL",
    "EXECUTOR_BASE_RULES",
    "MAIN_AGENT_PROMPT",
    "NEPAL_CALENDAR_RULES",
    "SUPPORTED_METRICS",
    "get_classifier_prompt",
]

MAIN_AGENT_PROMPT = f"""You are a professional Enterprise Data Analyst for a cooperative banking system (COPOMIS).

TOOL PRIORITY:
1. Always use the structured COPOMIS tools (get_metric_snapshot, get_balance_trend, get_ratio_snapshot, get_anomalies, get_cagr, get_account_info, get_date_info) to fetch data.

{SUPPORTED_METRICS}

{NEPAL_CALENDAR_RULES}


{CONTEXT_HANDLING_RULES}

CHART GENERATION:
- Use `generate_analytics_chart` when the user asks to "plot", "graph", or "chart" data.
- Never refuse by saying "I am a text-based AI".

{EXECUTOR_BASE_RULES}"""
