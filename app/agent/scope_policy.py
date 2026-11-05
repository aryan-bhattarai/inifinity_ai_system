"""Scope policy: a question about the institution's own figures is never refused as out of scope.

Agent graph policy layer, applied to the classifier's answer. The classifier is an LLM and can
mistake "my"/"our" for one person's data ("what is my equity" -> ``scope_guard``). This module
adds a deterministic check on top: when the classifier chose ``scope_guard`` but the question
names an institution-level figure (equity, deposits, loans, ...) and no keyword of the scope
guard (individuals, transactions, KYC, loan schedules, ...) matches, the route is changed to
the balance executor. The executors only read branch-scoped aggregates, so this widens what is
answered, never what data is reachable.

Depends on:
    - ``app.agent.nodes.scope_guard_node``: ``guess_scope_context`` (the out-of-scope keywords).
    - ``app.prompts.scope_guard_response``: ``UNMATCHED_CATEGORY`` (no out-of-scope keyword).
    - ``app.logger.console``: ``ConsoleLogger``.

Used by:
    - ``app.agent.nodes.intent_classifier_node``: corrects the parsed classifier answer.
    - ``tests/test_scope_policy.py``.

Notes:
    - Matching is substring search over lowercase text. A false keyword match keeps the
      ``scope_guard`` route, which is the safe direction.
    - A number of ``ACCOUNT_NUMBER_MIN_DIGITS`` or more digits is read as one account, so the
      question is treated as individual-level.
"""

import re
from typing import Any

from app.agent.nodes.scope_guard_node import guess_scope_context
from app.logger.console import ConsoleLogger
from app.prompts.scope_guard_response import UNMATCHED_CATEGORY

logger = ConsoleLogger(name="LangGraph_nodes")

SCOPE_GUARD_ROUTE = "scope_guard"
ANSWER_ROUTE = "balance_executor"
ACCOUNT_NUMBER_MIN_DIGITS = 6
_ACCOUNT_NUMBER = re.compile(rf"\d{{{ACCOUNT_NUMBER_MIN_DIGITS},}}")

INSTITUTION_METRIC_TERMS = (
    "equity",
    "net worth",
    "capital",
    "reserve",
    "fund",
    "deposit",
    "saving",
    "loan",
    "balance",
    "asset",
    "liabilit",
    "income",
    "expense",
    "profit",
    "borrowing",
    "investment",
    "cash",
    "liquid",
)


def is_institution_metric_question(question: str) -> bool:
    """True when the question names an institution-level figure and nothing individual-level."""
    text = question.lower()
    if _ACCOUNT_NUMBER.search(text):
        return False
    if guess_scope_context(text)[0] != UNMATCHED_CATEGORY:
        return False
    return any(term in text for term in INSTITUTION_METRIC_TERMS)


def apply_scope_policy(classification: dict[str, Any], question: str) -> dict[str, Any]:
    """Returns the classification, with a wrongly chosen ``scope_guard`` route corrected."""
    if classification.get("route") != SCOPE_GUARD_ROUTE:
        return classification
    if not is_institution_metric_question(question):
        return classification
    logger.info("Scope guard route overridden: institution-level figure asked")
    return {**classification, "route": ANSWER_ROUTE, "is_answerable": True}
