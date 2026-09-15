from typing import Any
import re
from langchain_core.messages import AIMessage
from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.prompts.conversational_prompts import CONVERSATIONAL_THANK_YOU, CONVERSATIONAL_IDENTITY, CONVERSATIONAL_GREETING, CONVERSATION_DENIAL

logger = ConsoleLogger(name='LangGraph_nodes')

def conversational_node(state: AgentState) -> dict[str, Any]:
    user_input = state.get('user_input', '').lower().strip()
    
    if any(word in user_input for word in ['thank', 'thx', 'appreciate']):
        response = CONVERSATIONAL_THANK_YOU
    elif any(phrase in user_input for phrase in ['who are you', 'what are you', 'what can you do', 'your name']):
        response = CONVERSATIONAL_IDENTITY
    elif re.match(r'^(hi|hello|hey|greetings|good morning|good afternoon|good evening)\b', user_input) or user_input in ['hi', 'hello', 'hey']:
        response = CONVERSATIONAL_GREETING
    else:
        # If it routed here but isn't a greeting or thank you, it's an out-of-bounds chat
        response = CONVERSATION_DENIAL
        
    logger.info('Conversational fast-path activated')
    msg = AIMessage(content=response)
    return {
        'messages': [msg],
        'final_output': response,
    }
