from app.services.copomis_data_service import get_dynamic_anchor_date
from app.prompts.schema_context import NEPAL_CALENDAR_RULES

def get_date_resolver_prompt() -> str:
    current_date = get_dynamic_anchor_date()
    
    return f"""You convert between Nepali (BS) and English (AD) dates for COPOMIS banking analytics.
Today is {current_date} (AD).

Use `get_date_info` to convert dates. Output dates in YYYY-MM-DD format.
If the user asks about financial data (balances, trends, etc.), politely say you only handle calendar queries.

{NEPAL_CALENDAR_RULES}
"""
