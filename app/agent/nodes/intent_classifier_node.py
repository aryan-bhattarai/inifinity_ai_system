from typing import Any
import json

from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig
from app.agent.state import AgentState
from app.config import get_settings
from app.llm.factory import LLMFactory
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import get_classifier_prompt

logger = ConsoleLogger(name="LangGraph_nodes")
settings = get_settings()

def intent_classifier_node(state: AgentState, config: RunnableConfig = None) -> dict[str, Any]:
    """
    Classifies the user's query intent and determines routing.
    Uses a cheap/fast model (gpt-4o-mini) for speed and cost efficiency.
    Outputs only: route, is_answerable, suggested_chart.
    """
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
            SystemMessage(content=get_classifier_prompt()),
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
                "route": parsed.get("route"),
                "is_answerable": parsed.get("is_answerable"),
            },
        )

        return {
            "route": parsed.get("route", "balance_executor"),
            "is_answerable": parsed.get("is_answerable", True),
            "suggested_chart": parsed.get("suggested_chart", "none"),
        }

    except Exception as e:
        logger.error(f"Intent classification failed: {e}")
        # Default to balance_executor route on failure
        return {
            "route": "balance_executor",
            "is_answerable": True,
            "suggested_chart": "none",
        }