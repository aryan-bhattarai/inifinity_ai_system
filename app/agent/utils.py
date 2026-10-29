"""Helpers shared by the executor nodes: history pruning and branch-context prompt text.

``prune_messages`` keeps only the last N human-initiated turns of the message list to avoid
token growth from old tool results, then ``fit_to_budget`` shortens the oldest tool results until
all text fits ``MAX_PROMPT_CHARS`` so a model call can never exceed the context window. ``format_branch_context`` renders the authorised user and
branch scope as a prompt suffix that tells the LLM to stay within the allowed branches (the
tools enforce the real restriction; the prompt text is advisory only).

Depends on:
    - ``app.config``: ``MAX_PROMPT_CHARS``.
    - ``langchain_core``: message types.

Used by:
    - ``app.agent.nodes`` executor nodes (balance, ratio, trend, anomaly, comparison,
      validation, report orchestrator, date resolver): prune history and append branch context.
    - ``tests/test_tenancy.py``: tests ``format_branch_context``.

Notes:
    - Without a user context the text tells the model not to assume branch access.
"""

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage

from app.config import get_settings

OMITTED_TOOL_RESULT = "[An earlier tool result was removed to fit the size limit.]"


def _text_size(message: BaseMessage) -> int:
    """Characters a message contributes to the prompt (text plus tool-call arguments)."""
    return len(str(message.content)) + len(str(getattr(message, "tool_calls", "") or ""))


def fit_to_budget(messages: list[BaseMessage], max_chars: int) -> list[BaseMessage]:
    """Shortens the oldest tool results until the messages fit ``max_chars``.

    Messages are never removed, only the content of a ToolMessage is replaced, so every tool call
    still has its answer. If nothing more can be shortened the rest is returned unchanged.
    """
    result = list(messages)
    total = sum(_text_size(m) for m in result)
    for index, message in enumerate(result):
        if total <= max_chars:
            break
        if isinstance(message, ToolMessage) and len(str(message.content)) > len(
            OMITTED_TOOL_RESULT
        ):
            total -= len(str(message.content)) - len(OMITTED_TOOL_RESULT)
            result[index] = ToolMessage(
                content=OMITTED_TOOL_RESULT, name=message.name, tool_call_id=message.tool_call_id
            )
    return result


def prune_messages(
    messages: list[BaseMessage], num_turns: int = 2, max_chars: int | None = None
) -> list[BaseMessage]:
    """
    Prunes the message history to the last `num_turns` Human-initiated turns, then keeps the
    total text under ``max_chars`` (default: the ``MAX_PROMPT_CHARS`` setting) by shortening the
    oldest tool results. Safely prevents token snowballing without breaking tool sequences.
    """
    limit = get_settings().MAX_PROMPT_CHARS if max_chars is None else max_chars
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(human_indices) > num_turns:
        messages = messages[human_indices[-num_turns] :]
    return fit_to_budget(messages, limit)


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
