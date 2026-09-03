"""
Pipeline smoke test — runs 3 questions through the COPOMIS agent graph.
Tests the full pipeline: load_memory → security → intent_classifier → llm_reasoner → ... → END
"""

import os
import sys
import traceback

# Load env
from dotenv import load_dotenv
load_dotenv()

from langchain_core.messages import HumanMessage, AIMessage, ToolMessage


def run_test():
    print("=" * 60)
    print("COPOMIS Agent Pipeline Smoke Test")
    print("=" * 60)

    # Step 1: Build graph
    print("\n[1/4] Building graph...")
    try:
        from app.agent.graph import build_graph
        graph = build_graph()
        print("  [OK] Graph compiled successfully")
        print(f"  Nodes: {list(graph.get_graph().nodes.keys())}")
    except Exception as e:
        print(f"  [FAIL] Graph build FAILED: {e}")
        traceback.print_exc()
        return

    # Step 2: Test intent classifier standalone
    print("\n[2/4] Testing intent classifier node standalone...")
    try:
        from app.agent.nodes.intent_classifier_node import intent_classifier_node
        test_state = {
            "user_input": "What is the current total deposits?",
            "messages": [],
            "tool_retries": 0,
        }
        result = intent_classifier_node(test_state)
        print(f"  [OK] Intent classifier OK")
        print(f"  Category: {result.get('category')}")
        print(f"  Intent: {result.get('intent')}")
        print(f"  Route: {result.get('route')}")
        print(f"  Required metrics: {result.get('required_metrics')}")
    except Exception as e:
        print(f"  [FAIL] Intent classifier FAILED: {e}")
        traceback.print_exc()

    # Step 3: Run 3 questions through the full pipeline
    test_questions = [
        "Show me the 30-day trend for regular saving deposits in September 2024",
    ]

    print("\n[3/4] Running full pipeline with test question...")
    config = {"configurable": {"thread_id": "smoke_test_multi_exec_8"}}

    for i, question in enumerate(test_questions, 1):
        print(f"\n  --- Question {i}: \"{question}\" ---")
        try:
            final_state = graph.invoke(
                {"user_input": question},
                config=config,
            )

            # Extract results
            messages = final_state.get("messages", [])
            final_output = final_state.get("final_output", "")
            query_tag = final_state.get("query_tag", {})
            route = final_state.get("route", "unknown")
            security_violation = final_state.get("security_violation", "")

            # Count message types
            ai_msgs = [m for m in messages if isinstance(m, AIMessage)]
            tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]

            print(f"  [OK] Pipeline completed")
            print(f"    Route: {route}")
            print(f"    Messages: {len(messages)} total ({len(ai_msgs)} AI, {len(tool_msgs)} Tool)")
            print(f"    Tag: {query_tag.get('category', 'N/A')} | {query_tag.get('intent', 'N/A')} | {query_tag.get('complexity', 'N/A')}")
            if security_violation:
                print(f"    [WARN] Security: {security_violation}")

            # Show final response (first 200 chars)
            if final_output:
                preview = final_output[:200].replace("\n", " ")
                print(f"    Response: {preview}...")
            elif ai_msgs:
                last_ai = ai_msgs[-1].content or ""
                preview = last_ai[:200].replace("\n", " ")
                print(f"    Response: {preview}...")
            else:
                print(f"    Response: (empty)")

        except Exception as e:
            print(f"  [FAIL] Pipeline FAILED: {e}")
            traceback.print_exc()

    # Step 4: Summary
    print("\n" + "=" * 60)
    print("[4/4] Smoke test complete!")
    print("=" * 60)


if __name__ == "__main__":
    run_test()
