"""System prompt for the BS/AD date resolver node.

Agent graph prompt layer. ``get_date_resolver_prompt`` returns the system prompt for the
node that converts between Nepali (BS) and English (AD) dates through the ``get_date_info``
tool. It tells the model to refuse financial questions and only handle calendar queries.

Depends on:
    - ``app.prompts.schema_context``: ``NEPAL_CALENDAR_RULES`` block.
    - ``app.services.copomis_data_service``: ``get_dynamic_anchor_date`` for today.

Used by:
    - ``app.agent.nodes.date_resolver_node``: builds the node system prompt with it.

Notes:
    - Prompt text is behaviour: edit it only deliberately, it changes model output.
"""

from app.prompts.schema_context import NEPAL_CALENDAR_RULES
from app.services.copomis_data_service import get_data_range_note, get_dynamic_anchor_date


def get_date_resolver_prompt() -> str:
    """Return the date resolver system prompt with today's date."""
    current_date = get_dynamic_anchor_date()
    range_note = get_data_range_note()

    return f"""You convert between Nepali (BS) and English (AD) dates for COPOMIS banking analytics.
Today is {current_date} (AD).{range_note}

Use `get_date_info` to convert dates. Output dates in YYYY-MM-DD format.
If the user asks about financial data (balances, trends, etc.), politely say you only handle calendar queries.

{NEPAL_CALENDAR_RULES}
"""
