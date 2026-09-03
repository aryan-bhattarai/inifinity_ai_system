from typing import Any
from langchain_core.messages import AIMessage
from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.prompts.agent_prompts import CONVERSATIONAL_THANK_YOU, CONVERSATIONAL_IDENTITY, CONVERSATIONAL_GREETING

logger = ConsoleLogger(name='LangGraph_nodes')

def conversational_node(state: AgentState) -> dict[str, Any]:
    user_input = state.get('user_input', '').lower()
    if 'thank' in user_input:
        response = CONVERSATIONAL_THANK_YOU
    elif 'who are you' in user_input or 'what are you' in user_input:
        response = CONVERSATIONAL_IDENTITY
    else:
        response = CONVERSATIONAL_GREETING
    logger.info('Conversational fast-path activated')
    msg = AIMessage(content=response)
    return {
        'messages': [msg],
        'final_output': response,
    }
