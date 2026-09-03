from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from app.agent.state import AgentState
from app.config import get_settings
from app.llm.factory import LLMFactory
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import PRESENTER_AGENT_PROMPT

logger = ConsoleLogger(name="LangGraph_nodes")
settings = get_settings()


def presenter_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """
    Takes the final raw analysis and rewrites it into a crisp, professional summary.
    """
    messages = state.get("messages", [])
    if not messages:
        return {}

    last_msg = messages[-1]

    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if human_indices:
        recent_messages = messages[human_indices[-1] :]
    else:
        recent_messages = messages

    # Only rewrite if there's actual content and tools were used in this turn
    has_fetched_data = any(isinstance(m, ToolMessage) for m in recent_messages)

    if has_fetched_data and hasattr(last_msg, "content") and last_msg.content:
        try:
            presenter_client = LLMFactory.create_client(
                provider=settings.PRESENTER_LLM_PROVIDER,
                model_name=settings.PRESENTER_LLM_MODEL,
                api_key=settings.PRESENTER_LLM_API_KEY,
                streaming=True,
            )

            presentation_prompt = SystemMessage(content=PRESENTER_AGENT_PROMPT)

            last_human = next(
                (m for m in reversed(messages) if isinstance(m, HumanMessage)), None
            )

            final_messages = [presentation_prompt]
            if last_human:
                final_messages.append(last_human)

            final_messages.append(
                HumanMessage(content=f"Raw Analysis to summarize:\n{last_msg.content}")
            )

            invoke_config = config.copy()
            cb = config.get("configurable", {}).get("presenter_callback")
            if cb:
                invoke_config["callbacks"] = [cb]

            response = presenter_client.invoke(final_messages, config=invoke_config)
            from langchain_core.messages import AIMessage
            return {"messages": [AIMessage(content=response.content)]}

        except Exception as e:
            logger.error(f"Presenter Node failed: {e}")

    return {}
