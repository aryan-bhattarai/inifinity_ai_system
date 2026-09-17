from typing import Any

from langchain_core.messages import AIMessage

from app.agent.state import AgentState
from app.logger.console import ConsoleLogger
from app.prompts.scope_guard_response import get_scope_guard_response

logger = ConsoleLogger(name="LangGraph_nodes")

# Map subcategories to the additional data they need
_ADDITIONAL_DATA_MAP = {
    "Customer": "customer/account-level data",
    "Credit Risk": "loan schedule, repayment, and delinquency data",
    "Branch": "branch dimension data",
    "Transactions": "transaction-level data",
    "Pricing": "account/product rate data",
    "Collateral": "collateral valuation + loan linkage data",
    "KYC": "KYC/customer document data",
    "AML": "transaction/customer/AML rule data",
}


def scope_guard_node(state: AgentState) -> dict[str, Any]:
    """
    Handles queries that cannot be answered from COPOMIS account-head snapshot data.
    Returns a polite explanation of what additional data would be needed.
    """
    subcategory = state.get("subcategory", "")
    category = state.get("category", "")

    additional_data = _ADDITIONAL_DATA_MAP.get(
        subcategory, "additional CBS datasets beyond account-head snapshots"
    )

    response = get_scope_guard_response(category, additional_data)

    logger.info(
        "Scope guard activated",
        metadata={"category": category, "subcategory": subcategory},
    )

    scope_msg = AIMessage(content=response)

    return {
        "messages": [scope_msg],
        "final_output": response,
    }
