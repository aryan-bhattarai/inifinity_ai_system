"""Canned replies for the conversational node.

Agent graph prompt layer. Defines fixed response strings (greeting, identity, thank-you
and a denial for general chat) and ``build_capabilities_reply``, the answer to "what can you
help me with", built from the metric names so it always lists what can really be asked. They
are returned directly without calling an LLM.

Used by:
    - ``app.agent.nodes.conversational_node``: returns these strings.
    - ``app.prompts.agent_prompts``: re-exports them.
"""

from collections.abc import Sequence

CONVERSATIONAL_THANK_YOU = "You are welcome! Let me know if you need any further analysis."
CONVERSATIONAL_IDENTITY = "I am the COPOMIS Analytical Agent, an AI designed to help you analyze cooperative banking data. You can ask me about account balances, financial ratios, historical trends, and anomalies!"
CONVERSATIONAL_GREETING = (
    "Hello! I am your COPOMIS Analytical Agent. How can I assist you with your banking data today?"
)
CAPABILITIES_TEMPLATE = """I answer questions about your cooperative's figures, for the branches you are allowed to see:

- **Figures on any date:** {metrics}, and the bank balance.
- **Ratios:** such as the credit-deposit ratio, and how they changed.
- **Trends and growth:** daily, monthly or yearly movement, and growth rates (CAGR).
- **Comparisons:** between branches or between dates.
- **Unusual changes:** anomalies and the largest movements, plus data checks.
- **Summary report:** the overall position in one answer.

Dates can be given in BS (for example 2082 Ashadh 31) or AD. I work from aggregated figures, so I cannot show individual customers, accounts or transactions."""


def build_capabilities_reply(metric_names: Sequence[str]) -> str:
    """The "what can you help me with" answer, naming every metric that can be asked about."""
    return CAPABILITIES_TEMPLATE.format(metrics=", ".join(metric_names))


CONVERSATION_DENIAL = "I apologize, but I am a specialized analytical agent designed exclusively for COPOMIS cooperative banking data. I do not engage in general chat or answer queries outside the scope of your financial analytics. Please let me know how I can assist you with your data today."
