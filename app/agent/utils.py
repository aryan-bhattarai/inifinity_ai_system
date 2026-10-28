"""Helpers shared by the executor nodes: history pruning and branch-context prompt text.

``prune_messages`` keeps only the last N human-initiated turns of the message list to avoid
token growth from old tool results. ``format_branch_context`` renders the authorised user and
branch scope as a prompt suffix that tells the LLM to stay within the allowed branches (the
tools enforce the real restriction; the prompt text is advisory only).

Depends on:
    - ``langchain_core``: message types.

Used by:
    - ``app.agent.nodes`` executor nodes (balance, ratio, trend, anomaly, comparison,
      validation, report orchestrator, date resolver): prune history and append branch context.
    - ``tests/test_tenancy.py``: tests ``format_branch_context``.

Notes:
    - Without a user context the text tells the model not to assume branch access.
"""

from langchain_core.messages import BaseMessage, HumanMessage


def prune_messages(messages: list[BaseMessage], num_turns: int = 2) -> list[BaseMessage]:
    """
    Prunes the message history to the last `num_turns` Human-initiated turns.
    Safely prevents token snowballing from past heavy ToolMessages without breaking active tool sequences.
    """
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(human_indices) <= num_turns:
        return messages
    return messages[human_indices[-num_turns] :]


def format_branch_context(user_context: dict | None) -> str:
    """Render the user and branch scope as a system prompt suffix (advisory for the LLM)."""
    if not user_context:
        return "\n\nBRANCH ACCESS: You are running without an authorized user context. Do not assume any specific branch access."

    full_name = user_context.get("full_name", "Unknown")
    branches = user_context.get("allowed_branches", [])
    if user_context.get("all_branches"):
        branch_str = "ALL branches of your organization"
    else:
        branch_str = ", ".join(branches) if branches else "NONE"

    return f"\n\nUSER CONTEXT:\n- You are answering for user: {full_name}\n- Authorized Branches: {branch_str}\n- When the user asks for their data without specifying a branch, leave branch_code NULL to get data for all their authorized branches.\n- NEVER query branches they are not authorized to see."
