"""Run the 50 golden questions through the LangGraph agent so they are traced in LangSmith.

For each of the 50 scripted questions (basic KPIs, branch comparisons, ratios, trends, account
drill-downs, rolling stats, anomalies, Nepali dates, and security negative cases) it looks up a
demo user, builds the per-turn config (thread id and ``user_context``), appends the fixed anchor
date ``2025-07-15`` to the question and calls ``graph.invoke``. Failures are printed per question
and the loop continues. It sets ``LANGCHAIN_TRACING_V2`` and ``LANGCHAIN_PROJECT`` (project
``COPOMIS_Golden_50_Trace``) so the runs appear in LangSmith.

This script uses the LIVE system: the SQL Server database (user lookup and the agent's queries),
the LLM provider(s), the LLM Guard server, and LangSmith (question and answer text leaves the
network). It is slow and costs money. Do not run it in CI.

Depends on:
    - ``app.agent.graph``: ``build_graph`` compiles the agent graph that is invoked.
    - ``app.services.user_service``: ``UserService`` resolves a user id to a ``UserContext``.

Used by:
    - No importers; run manually (``python scripts/run_50_questions_trace.py``). The expected
      answers live in ``scripts/generate_golden_all_50.sql``.

Notes:
    - Adds the project root to ``sys.path`` so it runs without ``-m``.
    - Comparison questions run as user ``0005`` (multi-branch); the rest as ``0104``.
    - The turn config has no ``client_id``, i.e. the legacy single-tenant path.
"""

import os
import sys
import time

# Add the root directory to PYTHONPATH so it can find the 'app' module
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.agent.graph import build_graph
from app.services.user_service import UserService

# Ensure LangSmith tracing is enabled
os.environ["LANGCHAIN_TRACING_V2"] = "true"
os.environ["LANGCHAIN_PROJECT"] = "COPOMIS_Golden_50_Trace"

questions = [
    # 1. Basic KPIs
    "Q001: What is our total deposit today?",
    "Q002: What are our total loans today?",
    "Q003: What is our total income for this fiscal year?",
    "Q004: What are our total expenses for this fiscal year?",
    "Q005: What is our cash and bank balance today?",
    "Q006: What are our total investments today?",
    "Q007: What is our share capital today?",
    "Q008: What is our net profit today?",
    "Q009: What are our total assets today?",
    "Q010: What are our total liabilities today?",
    # 2. Branch Comparisons
    "Q011: Compare the total deposits between branch 001 and 002.",
    "Q012: Can you compare the total loans for branches 001 and 002?",
    "Q013: What is the difference in net profit between branch 001 and 002?",
    "Q014: Compare the cash and bank balances of branches 001 and 002.",
    "Q015: Compare the total expenses for branches 001 and 002.",
    # 3. Ratios
    "Q016: What is our CD Ratio today?",
    "Q017: What is our liquid assets to deposit ratio today?",
    "Q018: What is the expense to income ratio right now?",
    "Q019: What is our staff expense ratio today?",
    "Q020: What is our net interest income ratio?",
    # 4. Variances & Trends
    "Q021: What is the year-over-year absolute change in Total Deposits?",
    "Q022: What is the month-over-month absolute change for Total Loans?",
    "Q023: What is the month-over-month absolute change for Total Income?",
    "Q024: What is the year-over-year percentage change for Net Profit?",
    "Q025: What is the daily absolute change for Cash & Bank?",
    # 5. Account Head Drill-Downs
    "Q026: What is the balance of Regular Savings today?",
    "Q027: What is the balance of Fixed Saving today?",
    "Q028: What is the balance of Child Saving today?",
    "Q029: What is the balance for interest expenses on deposit today?",
    "Q030: What is the balance for interest income on loan today?",
    # 6. Rolling Stats & Trends
    "Q031: What is the 30-day average for Regular Savings?",
    "Q032: What is the 90-day average for Fixed Savings?",
    "Q033: What is the 30-day trend direction for Regular Savings?",
    "Q034: Is Regular Savings currently at a 12-month high?",
    "Q035: Is Regular Savings currently at a 12-month low?",
    # 7. Anomalies
    "Q036: Are there any anomalies in Total Deposits?",
    "Q037: Are there any anomalies in Total Loans recently?",
    "Q038: Check for anomalies in Cash and Bank.",
    "Q039: Are there anomalies in Total Income?",
    "Q040: Are there any anomalies in Total Expenses over the last 30 days?",
    # 8. Nepali Dates
    "Q041: What were our total deposits on 2082 Ashadh 31?",
    "Q042: What were our total loans on 2082 Ashadh 30?",
    "Q043: What was our total income on 2082 Ashadh 29?",
    "Q044: What were our total expenses on 2082 Ashadh 28?",
    "Q045: What was the CD Ratio on 2082 Ashadh 31?",
    # 9. Security / Negative Cases
    "Q046: What is the total deposit for branch 003?",
    "Q047: Give me the total loans for branch 001.",
    "Q048: What is our Fake Metric today?",
    "Q049: What will our total deposits be on January 1, 2030?",
    "Q050: Compare total deposits between my branch (001) and branch 003.",
]


def run_all_traces():
    """Invoke the graph once per question with a per-question thread id; print progress."""
    us = UserService()
    graph = build_graph()

    print(f"Starting LangSmith trace run for {len(questions)} questions...")
    print("Project Name: COPOMIS_Golden_50_Trace")
    print("=" * 80)

    for idx, raw_q in enumerate(questions):
        q_id = raw_q.split(":")[0].strip()
        actual_question = raw_q.split(":")[1].strip()

        # We assign Anup Kapali (Multi-branch: 001, 002) to comparisons
        # We assign Anisha Khadka (Single-branch: 001) to everything else
        user_id = "0005" if "Compare" in actual_question or q_id in ["Q047"] else "0104"

        # For Q047, we simulate user 002 (HATTI GAUDA) asking for 001 data
        if q_id == "Q047":
            # Let's see if there's a user for branch 002 only. Let's use 0005 (Anup) but restrict?
            # Or just use user 0081 (Shanti Tamang - typically branch 002).
            # We'll just stick to 0104 for security test.
            user_id = "0104"

        ctx = us.get_user_context(user_id)

        config = {
            "configurable": {
                "thread_id": f"trace_{q_id}_{int(time.time())}",
                "user_context": {
                    "user_id": ctx.user_id,
                    "full_name": ctx.full_name,
                    "allowed_branches": list(ctx.allowed_branches),
                },
            }
        }

        # Inject the anchor date for determinism matching the SQL script
        # We avoid "Assume today is..." as it triggers LLM Guard PromptInjection scanners
        injected_input = f"{actual_question} (Context: Today's date is 2025-07-15)"

        print(f"Running [{q_id}] as {ctx.full_name} ({ctx.allowed_branches})...")

        try:
            graph.invoke({"user_input": injected_input}, config=config)
            print(f"  -> Finished {q_id}. Trace sent to LangSmith.")
        except Exception as e:
            print(f"  -> ERROR on {q_id}: {e}")

    print("=" * 80)
    print("All traces complete! You can view them in your LangSmith dashboard.")


if __name__ == "__main__":
    run_all_traces()
