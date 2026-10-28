# --- Conversational Responses ---
"""Canned replies for the conversational node.

Agent graph prompt layer. Defines fixed response strings (greeting, identity, thank-you
and a denial for general chat). They are returned directly without calling an LLM.

Depends on:

Used by:
    - ``app.agent.nodes.conversational_node``: returns these strings.
    - ``app.prompts.agent_prompts``: re-exports them.
"""

CONVERSATIONAL_THANK_YOU = "You are welcome! Let me know if you need any further analysis."
CONVERSATIONAL_IDENTITY = "I am the COPOMIS Analytical Agent, an AI designed to help you analyze cooperative banking data. You can ask me about account balances, financial ratios, historical trends, and anomalies!"
CONVERSATIONAL_GREETING = (
    "Hello! I am your COPOMIS Analytical Agent. How can I assist you with your banking data today?"
)
CONVERSATION_DENIAL = "I apologize, but I am a specialized analytical agent designed exclusively for COPOMIS cooperative banking data. I do not engage in general chat or answer queries outside the scope of your financial analytics. Please let me know how I can assist you with your data today."
