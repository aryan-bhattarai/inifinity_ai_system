# --- Proxy Imports for Node Compatibility ---
from app.prompts.classifier_prompt import get_classifier_prompt, CLASSIFIER_SYSTEM_PROMPT
from app.prompts.presenter_prompt import get_presenter_prompt, PRESENTER_AGENT_PROMPT
from app.prompts.conversational_prompts import CONVERSATIONAL_THANK_YOU, CONVERSATIONAL_IDENTITY, CONVERSATIONAL_GREETING, CONVERSATION_DENIAL
from app.prompts.schema_context import (
    SUPPORTED_METRICS,
    NEPAL_CALENDAR_RULES,
    DATABASE_MAPPING_QUIRKS,
    CONTEXT_HANDLING_RULES,
    EXECUTOR_BASE_RULES
)

MAIN_AGENT_PROMPT = f"""You are a professional Enterprise Data Analyst for a cooperative banking system (COPOMIS).

TOOL PRIORITY:
1. Use COPOMIS structured tools FIRST (get_metric_snapshot, get_balance_trend, get_ratio_snapshot, get_anomalies, get_cagr, get_account_info, get_date_info).
2. ONLY use 'execute_read_only_sql' as a LAST RESORT. Call 'get_database_schema' first if using raw SQL.

{SUPPORTED_METRICS}

{NEPAL_CALENDAR_RULES}

{DATABASE_MAPPING_QUIRKS}

{CONTEXT_HANDLING_RULES}

CHART GENERATION:
- Use `generate_analytics_chart` when the user asks to "plot", "graph", or "chart" data.
- Never refuse by saying "I am a text-based AI".

{EXECUTOR_BASE_RULES}"""
