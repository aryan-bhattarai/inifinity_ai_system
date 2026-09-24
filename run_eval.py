import json
import os
import sys
from langchain_core.messages import SystemMessage, HumanMessage
from app.agent.graph import build_graph
from app.llm.service import LLMService

# Use UTF-8 for windows printing
sys.stdout.reconfigure(encoding='utf-8')

DATA_PATH = r"C:\Users\aryan\OneDrive\Documents\infodev docs\artifacts\query_results_cleaned.json"
OUT_PATH = r"C:\Users\aryan\Projects\INFINITY_AI_system\evaluation_report_v2.md"

def main():
    print("Loading data...")
    try:
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"Error loading data: {e}")
        return

    print(f"Loaded {len(data)} questions. Initializing graph...")
    graph = build_graph()
    judge_llm = LLMService()

    JUDGE_PROMPT = """
    Compare the expected answer and AI response for this financial query.
    Score exactly as one of the following strings (do not output anything else):
    EXACT_MATCH
    PARTIAL_MATCH
    WRONG
    
    Rules:
    - EXACT_MATCH: Same financial metric, same value, same date (format differences are fine). Both saying 'not found' or 'no data' is an EXACT MATCH.
    - PARTIAL_MATCH: Right metric and date, but value differs slightly or extra info added.
    - WRONG: Different metric, wrong value, or missing data when expected has data.
    """

    correct_count = 0
    partial_count = 0
    wrong_count = 0
    error_count = 0

    details = []

    print("Starting evaluation...")
    for i, q in enumerate(data):
        print(f"Processing {i+1}/{len(data)}: {q['id']}")
        try:
            # Invoke Graph
            res = graph.invoke(
                {"user_input": q["question"], "messages": [HumanMessage(content=q["question"])]}, 
                config={"configurable": {"thread_id": f"eval_{q['id']}"}}
            )
            
            # Extract tools
            tools_called = []
            for m in res.get("messages", []):
                if hasattr(m, "tool_calls") and m.tool_calls:
                    tools_called.extend([t["name"] for t in m.tool_calls])
            
            # Extract Answer
            ai_answer = res.get("final_output", "")
            if not ai_answer and res.get("messages"):
                ai_answer = str(res["messages"][-1].content)
            
            # LLM Judge
            judge_msg = [
                SystemMessage(content=JUDGE_PROMPT),
                HumanMessage(content=f"Question: {q['question']}\nExpected: {q['answer']}\nAI Response: {ai_answer}")
            ]
            score = judge_llm.invoke(judge_msg).content.strip()
            
            if "EXACT_MATCH" in score:
                correct_count += 1
            elif "PARTIAL_MATCH" in score:
                partial_count += 1
            else:
                wrong_count += 1
            
            # Build Report Section
            details.append(f"### Question: {q['id']} - {q['question']}\n")
            details.append(f"**Expected:** {q['answer']}\n")
            details.append(f"**AI Answer:** {ai_answer}\n")
            details.append(f"**Tools Called:** {', '.join(tools_called) if tools_called else 'None'}\n")
            details.append(f"**Score:** {score}\n\n---\n")
            
        except Exception as e:
            print(f"Error on {q['id']}: {e}")
            error_count += 1
            details.append(f"### Question: {q['id']} - {q['question']}\n**Score:** ERROR\n**Error:** {str(e)}\n\n---\n")

    print("Generating report...")
    try:
        with open(OUT_PATH, "w", encoding="utf-8") as f:
            f.write(f"# COPOMIS AI Evaluation Report (Automated Run)\n\n")
            f.write(f"## Summary\n")
            f.write(f"- Total Questions: {len(data)}\n")
            f.write(f"- Correct (Exact Match): {correct_count}\n")
            f.write(f"- Partial Match: {partial_count}\n")
            f.write(f"- Wrong: {wrong_count}\n")
            f.write(f"- Errors: {error_count}\n\n")
            
            if len(data) > 0:
                f.write(f"Accuracy (Exact): {(correct_count/len(data))*100:.1f}%\n\n")
                
            f.write(f"## Detailed Results\n\n")
            for d in details:
                f.write(d)
        print(f"Done! Report saved to {OUT_PATH}")
        print(f"FINAL_SCORE: {correct_count}/{len(data)} ({(correct_count/len(data))*100:.1f}%)")
    except Exception as e:
        print(f"Error saving report: {e}")

if __name__ == '__main__':
    main()
