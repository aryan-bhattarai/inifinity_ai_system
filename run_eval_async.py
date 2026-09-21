import json
import os
import sys
import asyncio
from langchain_core.messages import SystemMessage, HumanMessage
from app.agent.graph import build_graph
from app.llm.service import LLMService

# Use UTF-8 for windows printing
sys.stdout.reconfigure(encoding='utf-8')

DATA_PATH = r"C:\Users\aryan\OneDrive\Documents\infodev docs\artifacts\query_results_cleaned.json"
OUT_PATH = r"C:\Users\aryan\Projects\INFINITY_AI_system\evaluation_report_v3.md"
JSON_OUT = r"C:\Users\aryan\Projects\INFINITY_AI_system\eval_run_results_v3.json"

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

async def process_question(q, graph, judge_llm, sem, i, total):
    async with sem:
        print(f"Processing {i}/{total}: {q['id']}")
        try:
            # Invoke Graph asynchronously
            res = await graph.ainvoke(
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
            score_response = await judge_llm.ainvoke(judge_msg)
            score = score_response.content.strip()
            
            return {
                "id": q["id"],
                "question": q["question"],
                "expected": q["answer"],
                "ai_answer": ai_answer,
                "tools_called": tools_called,
                "score": score,
                "error": None
            }
            
        except Exception as e:
            print(f"Error on {q['id']}: {e}")
            return {
                "id": q["id"],
                "question": q["question"],
                "expected": q["answer"],
                "ai_answer": None,
                "tools_called": [],
                "score": "ERROR",
                "error": str(e)
            }

async def main_async():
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
    
    # We will process strictly ONE request at a time to respect limits and costs
    # We use a dummy semaphore of 1 just to keep the process_question signature the same
    sem = asyncio.Semaphore(1)
    
    results = []
    correct_count = 0
    partial_count = 0
    wrong_count = 0
    error_count = 0

    print("Starting strictly sequential evaluation...")
    for i, q in enumerate(data):
        # 1. Wait for the single question to completely finish
        r = await process_question(q, graph, judge_llm, sem, i+1, len(data))
        results.append(r)
        
        # 2. Update running counts
        score = r["score"]
        if "EXACT_MATCH" in score:
            correct_count += 1
        elif "PARTIAL_MATCH" in score:
            partial_count += 1
        elif "ERROR" in score:
            error_count += 1
        else:
            wrong_count += 1
            
        # 3. Save raw JSON results incrementally so data isn't lost if killed midway
        with open(JSON_OUT, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
            
        # 4. Rate limit pause to keep OpenRouter happy
        await asyncio.sleep(2)

    print("Generating markdown report...")
    try:
        with open(OUT_PATH, "w", encoding="utf-8") as f:
            f.write(f"# COPOMIS AI Evaluation Report (V3 - Architecture Fixes Applied)\n\n")
            f.write(f"## Summary\n")
            f.write(f"- Total Questions: {len(data)}\n")
            f.write(f"- Correct (Exact Match): {correct_count}\n")
            f.write(f"- Partial Match: {partial_count}\n")
            f.write(f"- Wrong: {wrong_count}\n")
            f.write(f"- Errors: {error_count}\n\n")
            
            if len(data) > 0:
                f.write(f"**Accuracy (Exact Match): {(correct_count/len(data))*100:.1f}%**\n\n")
                
            f.write(f"## Detailed Results\n\n")
            for r in results:
                f.write(f"### Question: {r['id']} - {r['question']}\n")
                f.write(f"**Expected:** {r['expected']}\n")
                
                if r["error"]:
                    f.write(f"**Score:** ERROR\n")
                    f.write(f"**Error Details:** {r['error']}\n\n---\n")
                else:
                    tools_str = ', '.join(r['tools_called']) if r['tools_called'] else 'None'
                    f.write(f"**AI Answer:** {r['ai_answer']}\n")
                    f.write(f"**Tools Called:** {tools_str}\n")
                    f.write(f"**Score:** {r['score']}\n\n---\n")
                    
        print(f"Done! Report saved to {OUT_PATH}")
        print(f"FINAL_SCORE: {correct_count}/{len(data)} ({(correct_count/len(data))*100:.1f}%)")
    except Exception as e:
        print(f"Error saving report: {e}")

if __name__ == '__main__':
    # On Windows we sometimes need to set the event loop policy for certain async ops, 
    # but for LangGraph default should be fine.
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main_async())
