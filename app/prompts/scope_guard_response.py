"""Response templates for questions outside the available data scope.

Agent graph prompt layer. ``get_scope_guard_response`` renders the message shown when a question
needs data the analytics system does not hold (individual members, transactions, KYC/AML, loan
schedules), or when the question could not be matched to anything the system answers
(``UNMATCHED_CATEGORY``). Both messages list questions the system can answer, so a refusal is
never a dead end.

Depends on:

Used by:
    - ``app.agent.nodes.scope_guard_node``: formats the reply for out-of-scope questions and
      names the category used when no keyword matched.
    - ``app.agent.scope_policy``: ``UNMATCHED_CATEGORY`` marks "no out-of-scope keyword matched".

Notes:
    - ``category`` and ``additional_data`` go through ``str.format``; callers must pass
      trusted or validated text, not raw LLM output.
"""

UNMATCHED_CATEGORY = "Unmatched"

SUGGESTED_QUESTIONS = (
    "What is our total balance?",
    "What is our total equity?",
    "What are our total deposits and loans?",
    "What is our CD ratio?",
    "How have deposits changed over the last 3 months?",
)

OUT_OF_SCOPE_RESPONSE = """
This question appears to involve **{category}**, which needs data the analytics system does not
hold ({additional_data}).

The analytics system works from aggregated daily account-head closing balances for your branches.
It can answer questions like:
{suggestions}

For individual members, granular transactions, loan schedules, KYC, or AML, please contact your IT
department to extend the data warehouse.
"""

UNMATCHED_RESPONSE = """
I could not match that question to the figures I can answer from. It may be worded in a way I did
not understand, so please try naming the figure you want.

The analytics system works from aggregated daily account-head closing balances for your branches.
It can answer questions like:
{suggestions}

For individual members, granular transactions, loan schedules, KYC, or AML, please contact your IT
department to extend the data warehouse.
"""


def _suggestion_lines() -> str:
    """The suggested questions as a Markdown list."""
    return "\n".join(f"- {question}" for question in SUGGESTED_QUESTIONS)


# --- Scope Guard Template ---
def get_scope_guard_response(category: str, additional_data: str) -> str:
    """Render the scope guard reply for a category and the data that would be needed."""
    if category == UNMATCHED_CATEGORY:
        return UNMATCHED_RESPONSE.format(suggestions=_suggestion_lines())
    return OUT_OF_SCOPE_RESPONSE.format(
        category=category,
        additional_data=additional_data,
        suggestions=_suggestion_lines(),
    )
