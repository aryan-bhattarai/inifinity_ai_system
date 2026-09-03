from typing import Any

from langchain_core.messages import SystemMessage

from app.agent.state import AgentState
from app.config import get_settings
from app.llm.factory import LLMFactory
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import CLASSIFIER_SYSTEM_PROMPT

logger = ConsoleLogger(name="LangGraph_nodes")
settings = get_settings()




def intent_classifier_node(state: AgentState) -> dict[str, Any]:
    """
    Classifies the user's query intent and determines routing.
    Uses a cheap/fast model (gpt-4o-mini) for speed and cost efficiency.
    """
    import json

    user_input = state.get("user_input", "")
    if not user_input:
        return {}

    try:
        classifier_client = LLMFactory.create_client(
            provider=settings.CLASSIFIER_LLM_PROVIDER,
            model_name=settings.CLASSIFIER_LLM_MODEL,
            api_key=settings.CLASSIFIER_LLM_API_KEY,
            temperature=0.0,
        )

        response = classifier_client.invoke([
            SystemMessage(content=CLASSIFIER_SYSTEM_PROMPT),
            {"role": "user", "content": user_input},
        ])

        # Parse the JSON response
        raw = response.content.strip()
        # Handle markdown code blocks if the LLM wraps in ```json
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip()

        parsed = json.loads(raw)

        logger.info(
            "Intent classified",
            metadata={
                "category": parsed.get("category"),
                "intent": parsed.get("intent"),
                "route": parsed.get("route"),
            },
        )

        return {
            "intent": parsed.get("intent", "Balance"),
            "category": parsed.get("category", "Balance & Position"),
            "subcategory": parsed.get("subcategory", ""),
            "route": parsed.get("route", "copomis_tools"),
            "required_metrics": parsed.get("required_metrics", []),
            "time_dimension": parsed.get("time_dimension", "today"),
            "is_answerable": parsed.get("is_answerable", True),
            "suggested_chart": parsed.get("suggested_chart", "none"),
        }

    except Exception as e:
        logger.error(f"Intent classification failed: {e}")
        # Default to copomis_tools route on failure
        return {
            "intent": "Balance",
            "category": "Balance & Position",
            "subcategory": "Current Balance",
            "route": "copomis_tools",
            "required_metrics": [],
            "time_dimension": "today",
            "is_answerable": True,
            "suggested_chart": "none",
        }
