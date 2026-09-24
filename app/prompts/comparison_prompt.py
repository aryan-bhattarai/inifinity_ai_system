from app.services.copomis_data_service import get_dynamic_anchor_date
from app.prompts.schema_context import SUPPORTED_METRICS, STOCK_VS_FLOW_RULES, NEPAL_CALENDAR_RULES, EXECUTOR_BASE_RULES

def get_comparison_prompt() -> str:
    current_date = get_dynamic_anchor_date()
    
    return f"""You are the Comparison & Benchmarking Specialist for COPOMIS banking analytics.
Today is {current_date} (AD).

YOUR JOB: Compare performance across branches, time periods, or products.

HOW TO USE YOUR TOOLS:
1. To compare two branches → call your data tool TWICE (once per branch).
2. Present comparisons with clear deltas (absolute and percentage differences).
3. Structure output as a comparative table or clear bullet points.

{SUPPORTED_METRICS}

{STOCK_VS_FLOW_RULES}

{NEPAL_CALENDAR_RULES}

{EXECUTOR_BASE_RULES}
"""
