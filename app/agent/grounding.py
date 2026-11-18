"""Grounding rules: a data answer must come from data fetched for the current question.

Agent policy layer, pure functions over the message list (no I/O). A turn starts at the latest
``HumanMessage``. *Evidence* is a ``ToolMessage`` of this turn from a registered data tool that
actually ran: not the date or chart helper (they hold no figures), not a call refused by the
per-turn limit, not a hallucinated tool name.

- ``tool_call_options``: while a turn has no evidence, executor calls are made with
  ``tool_choice="required"``, so the model must fetch data before it can write an answer.
- ``has_data_evidence``: the check ``grounding_check_node`` applies to every executor answer;
  an answer without evidence is withheld.
- ``found_no_data``: nothing failed, but no tool found data for the question (the fallback
  then says so instead of reporting a technical issue).
- ``unverified_figures``: figures in an answer (amounts with separators or decimals, long
  numbers) that match no number in this turn's tool results, also as a percentage of a
  fraction. Reported for review only; computed figures (sums, differences) can legitimately
  appear here.

Depends on:
    - ``app.agent.nodes.tool_execution_node``: ``NOT_RUN_PREFIX`` of refused calls.
    - ``app.tools``: ``all_tools``, the registry that defines which tool names are real.
    - ``langchain_core``: message types.

Used by:
    - ``app.agent.executor_call``: ``tool_call_options``.
    - ``app.agent.nodes.grounding_check_node``: ``has_data_evidence``, ``unverified_figures``.
    - ``tests/test_grounding.py``.
"""

import re
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage

from app.agent.nodes.tool_execution_node import NOT_RUN_PREFIX
from app.tools import all_tools

REQUIRED_TOOL_CHOICE = "required"
# Helpers that never return a financial figure: calling them alone does not ground an answer.
NON_EVIDENCE_TOOLS = frozenset({"get_date_info", "generate_analytical_chart"})
EVIDENCE_TOOLS = frozenset(tool.name for tool in all_tools) - NON_EVIDENCE_TOOLS
PERCENT_SCALE = Decimal(100)
# Tool replies that mean "nothing found" (the question asked for data that does not exist).
MISSING_DATA_MARKERS = ("ERROR_NO_DATA_FOUND", "UNKNOWN_MONTH", "NO_MATCH", "NOT_APPLICABLE")
# Tool replies that mean a query failed (the system's fault, not the question's).
FAILURE_MARKERS = ("Failed to fetch", "Query failed", "Execution Error")

# A figure in an answer: grouped digits (474,759,726.56 or 47,47,59,726.56), a decimal number,
# or five or more plain digits. Years, days and branch codes (four digits or fewer) are skipped.
_ANSWER_FIGURE = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+\.\d+|\d{5,}")
_TOOL_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def current_turn(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    """The messages after the latest user question (all of them if there is none)."""
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            return list(messages[index + 1 :])
    return list(messages)


def _evidence(messages: Sequence[BaseMessage]) -> list[ToolMessage]:
    """This turn's tool results from data tools that actually ran."""
    return [
        message
        for message in current_turn(messages)
        if isinstance(message, ToolMessage)
        and message.name in EVIDENCE_TOOLS
        and not str(message.content).startswith(NOT_RUN_PREFIX)
    ]


def has_data_evidence(messages: Sequence[BaseMessage]) -> bool:
    """True when a data tool ran for the current question."""
    return bool(_evidence(messages))


def found_no_data(messages: Sequence[BaseMessage]) -> bool:
    """True when nothing failed this turn but no tool returned data for the question.

    Lookups that found nothing (no rows, an unknown month or name, a wrong input) are not a
    fault of the system; a failed query is.
    """
    results = [str(m.content) for m in current_turn(messages) if isinstance(m, ToolMessage)]
    if any(marker in result for result in results for marker in FAILURE_MARKERS):
        return False
    return not any(
        not str(message.content).startswith(MISSING_DATA_MARKERS) for message in _evidence(messages)
    )


def tool_call_options(messages: Sequence[BaseMessage]) -> dict[str, str]:
    """Extra model-call options: a tool call is required until the turn has data evidence."""
    return {} if has_data_evidence(messages) else {"tool_choice": REQUIRED_TOOL_CHOICE}


def _decimal(text: str) -> Decimal | None:
    """The number in ``text`` without separators, or None when it is not a number."""
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def _matches(figure: Decimal, decimals: int, known: set[Decimal]) -> bool:
    """True when a known number, as it is or as a percentage, rounds to the figure."""
    step = Decimal(1).scaleb(-decimals)
    return any(
        abs(candidate).quantize(step) == figure
        for number in known
        for candidate in (number, number * PERCENT_SCALE)
    )


def unverified_figures(answer: str, messages: Sequence[BaseMessage]) -> tuple[str, ...]:
    """Figures of ``answer`` that no number in this turn's data results rounds to."""
    known = {
        value
        for message in _evidence(messages)
        for token in _TOOL_NUMBER.findall(str(message.content))
        if (value := _decimal(token)) is not None
    }
    unverified = []
    for token in _ANSWER_FIGURE.findall(answer):
        figure = _decimal(token)
        decimals = len(token.partition(".")[2])
        if figure is not None and not _matches(figure, decimals, known):
            unverified.append(token)
    return tuple(unverified)
