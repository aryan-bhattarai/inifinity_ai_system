"""Scope guard: explain politely when a question needs data the system does not hold.

Agent graph node for route ``scope_guard``. ``guess_scope_context`` uses keyword heuristics (no
LLM call, zero cost) to guess the out-of-scope topic (credit risk, transactions, pricing,
collateral, KYC, AML, customer analytics, branch operations, or ``UNMATCHED_CATEGORY`` when no
keyword matched) and the extra data that would be needed. ``scope_guard_node`` renders the canned response for that topic.

State keys:
    - Reads: ``user_input``.
    - Writes: ``messages`` (appends an ``AIMessage``) and ``final_output``.

Depends on:
    - ``app.agent.state``: ``AgentState``.
    - ``app.prompts.scope_guard_response``: ``get_scope_guard_response`` text template.
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``langchain_core``: ``AIMessage``.

Used by:
    - ``app.agent.graph``: node ``scope_guard_node``; next node is ``response_tagger_node``.
    - ``app.agent.scope_policy``: ``guess_scope_context`` tells whether any out-of-scope keyword
      matches.

Notes:
    - Matching is plain substring search over lowercase text, so short keywords can match
      inside longer words; the result only changes wording, not access.
"""

from typing import Any

from langchain_core.messages import AIMessage

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.prompts.scope_guard_response import UNMATCHED_CATEGORY, get_scope_guard_response

logger = ConsoleLogger(name="LangGraph_nodes")


def guess_scope_context(user_input: str) -> tuple[str, str]:
    """Uses a comprehensive zero-cost heuristic to guess the out-of-scope category."""
    text = user_input.lower()

    if any(
        w in text
        for w in [
            "risk",
            "delinquency",
            "schedule",
            "repayment",
            "npl",
            "overdue",
            "default",
            "missed",
            "payment",
            "arrears",
            "past due",
            "non-performing",
            "installment",
            "emi",
        ]
    ):
        return "Credit Risk", "loan schedule, repayment, and delinquency data"

    if any(
        w in text
        for w in [
            "transaction",
            "withdrawal",
            "transfer",
            "statement",
            "ledger",
            "mini-statement",
            "rtgs",
            "ips",
            "cheque",
            "clearance",
            "remittance",
        ]
    ):
        return "Transactions", "transaction-level data"

    if any(
        w in text
        for w in [
            "rate",
            "interest rate",
            "pricing",
            "slab",
            "premium",
            "penalty",
            "fee",
            "charge",
            "yield",
        ]
    ):
        return "Pricing", "account/product rate data"

    if any(
        w in text
        for w in [
            "collateral",
            "valuation",
            "pledge",
            "auction",
            "security",
            "mortgage",
            "guarantor",
            "land",
            "property",
            "vehicle",
        ]
    ):
        return "Collateral", "collateral valuation and loan linkage data"

    if any(
        w in text
        for w in ["kyc", "document", "identity", "citizenship", "passport", "pan", "verification"]
    ):
        return "KYC", "KYC and customer document data"

    if any(
        w in text
        for w in [
            "aml",
            "laundering",
            "suspicious",
            "str",
            "ctr",
            "pep",
            "watchlist",
            "sanction",
            "structuring",
        ]
    ):
        return "AML", "transaction monitoring and AML rule data"

    if any(
        w in text
        for w in [
            "customer",
            "member",
            "depositor",
            "borrower",
            "client",
            "holder",
            "who",
            "person",
            "individual",
            "name",
            "profile",
            "address",
            "phone",
            "contact",
            "demographics",
        ]
    ):
        return "Customer Analytics", "customer/account-level data"

    if any(w in text for w in ["service center", "manager", "teller"]):
        return "Branch Operations", "branch personnel/operations data"

    return UNMATCHED_CATEGORY, "additional CBS datasets beyond account-head snapshots"


def scope_guard_node(state: AgentState) -> dict[str, Any]:
    """
    Handles queries that cannot be answered from COPOMIS account-head snapshot data.
    Returns a polite explanation of what additional data would be needed.
    """
    user_input = state.get("user_input", "")
    category, additional_data = guess_scope_context(user_input)

    response = get_scope_guard_response(category, additional_data)

    logger.info(
        "Scope guard activated",
        metadata={"category": category},
    )

    scope_msg = AIMessage(content=response)

    return {
        "messages": [scope_msg],
        "final_output": response,
    }
