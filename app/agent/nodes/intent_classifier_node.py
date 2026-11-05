"""Intent classifier: pick the processing route for the user's question with a cheap LLM.

Agent graph node after the security gate. Sync ``intent_classifier_node`` and async
``async_intent_classifier_node`` send the classifier prompt plus the latest question, as the
input Guard sanitised it (the last ``HumanMessage``, not the raw ``user_input``), to a small
model created by ``LLMFactory`` (provider, model and key come from settings; temperature 0)
and parse its JSON reply (optionally wrapped in a Markdown code fence). The async variant
also applies ``asyncio.wait_for`` with ``PRIMARY_LLM_TIMEOUT``. On ANY error (timeout, bad
JSON, provider failure) the node fails soft to route ``balance_executor`` with
``is_answerable`` True.

State keys:
    - Reads: ``messages`` (last ``HumanMessage``).
    - Writes: ``route``, ``is_answerable``, ``suggested_chart``. Returns an empty update when
      there is no question.

Depends on:
    - ``app.agent.scope_policy``: ``apply_scope_policy`` corrects a wrongly chosen ``scope_guard``.
    - ``app.agent.state``: ``AgentState``.
    - ``app.config``: classifier provider, model, key, timeout and retry settings.
    - ``app.llm.factory``: ``LLMFactory`` creates the provider client.
    - ``app.prompts.agent_prompts``: ``get_classifier_prompt``.
    - ``app.logger.console``: ``ConsoleLogger``.

Used by:
    - ``app.agent.graph``: registered as one ``RunnableLambda``; ``route_query`` reads
      ``route``.
    - ``tests/test_graph_async_sync.py``: patches ``_get_classifier_client``.

Notes:
    - A ``scope_guard`` route for a question about the institution's own figures ("what is my
      equity") is changed to ``balance_executor`` by the scope policy.
    - The LLM reply is untrusted. The route is not validated here; ``route_query`` maps
      unknown values to ``balance_executor``.
    - ``is_answerable`` and ``suggested_chart`` come straight from the model output.
"""

import asyncio
import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from app.agent.scope_policy import apply_scope_policy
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


def _guarded_question(state: AgentState) -> str:
    """The latest question as the input Guard left it (never the raw ``user_input``)."""
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage):
            return message.content if isinstance(message.content, str) else ""
    return ""


def _classification_update(parsed: dict[str, Any], question: str) -> dict[str, Any]:
    """The state update for a parsed classifier answer, after the scope policy has checked it."""
    corrected = apply_scope_policy(parsed, question)
    return {
        "route": corrected.get("route", "balance_executor"),
        "is_answerable": corrected.get("is_answerable", True),
        "suggested_chart": corrected.get("suggested_chart", "none"),
    }


def _get_classifier_client():
    """Create the classifier LLM client from settings (zero temperature, bounded timeout)."""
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
    user_input = _guarded_question(state)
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

        return _classification_update(parsed, user_input)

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
    user_input = _guarded_question(state)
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

        return _classification_update(parsed, user_input)

    except Exception as e:
        logger.error(f"Async intent classification failed: {e}")
        return {
            "route": "balance_executor",
            "is_answerable": True,
            "suggested_chart": "none",
        }
