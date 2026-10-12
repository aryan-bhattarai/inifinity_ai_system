import asyncio
import json
from typing import Any

from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.config import get_settings
from app.llm.factory import LLMFactory
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import get_classifier_prompt

logger = ConsoleLogger(name="LangGraph_nodes")
settings = get_settings()


def _parse_classifier_response(raw_content: str) -> dict[str, Any]:
    raw = raw_content.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    return json.loads(raw)


def _get_classifier_client():
    return LLMFactory.create_client(
        provider=settings.CLASSIFIER_LLM_PROVIDER,
        model_name=settings.CLASSIFIER_LLM_MODEL,
        api_key=settings.CLASSIFIER_LLM_API_KEY,
        temperature=0.0,
        timeout=settings.PRIMARY_LLM_TIMEOUT,
        max_retries=settings.LLM_MAX_RETRIES,
    )


def intent_classifier_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """Classifies the user's query intent and determines routing (sync).

    Uses a cheap/fast model (gpt-4o-mini) with strict timeout enforcement.
    Outputs only: route, is_answerable, suggested_chart.
    """
    user_input = state.get("user_input", "")
    if not user_input:
        return {}

    try:
        classifier_client = _get_classifier_client()
        messages = [
            SystemMessage(content=get_classifier_prompt()),
            {"role": "user", "content": user_input},
        ]
        response = classifier_client.invoke(messages, config=config)
        parsed = _parse_classifier_response(response.content)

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
        return {
            "route": "balance_executor",
            "is_answerable": True,
            "suggested_chart": "none",
        }


async def async_intent_classifier_node(
    state: AgentState, config: RunnableConfig | None = None
) -> dict[str, Any]:
    """Classifies the user's query intent and determines routing (async)."""
    user_input = state.get("user_input", "")
    if not user_input:
        return {}

    try:
        classifier_client = _get_classifier_client()
        messages = [
            SystemMessage(content=get_classifier_prompt()),
            {"role": "user", "content": user_input},
        ]
        response = await asyncio.wait_for(
            classifier_client.ainvoke(messages, config=config),
            timeout=settings.PRIMARY_LLM_TIMEOUT,
        )
        parsed = _parse_classifier_response(response.content)

        logger.info(
            "Intent classified (async)",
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
        logger.error(f"Async intent classification failed: {e}")
        return {
            "route": "balance_executor",
            "is_answerable": True,
            "suggested_chart": "none",
        }