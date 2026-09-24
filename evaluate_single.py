import argparse
import json
import os
import sys
import asyncio
from typing import Any

from langchain_core.messages import HumanMessage, ToolMessage, AIMessage
from app.agent.graph import build_graph

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=int, required=True, help="Index of the question to run")
    args = parser.parse_args()
    
    index = args.index
    data_path = r"C:\Users\aryan\OneDrive\Documents\infodev docs\artifacts\query_results_cleaned.json"
    
    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    if index >= len(data):
        print(f"Index {index} is out of bounds. Only {len(data)} questions available.")
        sys.exit(1)
        
    item = data[index]
    question = item.get("question", "")
    expected_answer = item.get("answer", "")
        
    print(f"--- RUNNING QUESTION {index + 1}/{len(data)} ---")
    print(f"Q: {question}")
    
    graph = build_graph()
    inputs = {
        "user_input": question,
        "messages": [HumanMessage(content=question)]
    }
    
    tools_called = []
    
    try:
        res = graph.invoke(inputs)
        
        final_output = res.get("final_output", "")
        if not final_output and res.get("messages"):
            final_output = res["messages"][-1].content
            
        for m in res.get("messages", []):
            if isinstance(m, AIMessage) and hasattr(m, 'tool_calls') and m.tool_calls:
                for t in m.tool_calls:
                    tools_called.append(t['name'])
                    
    except Exception as e:
        final_output = f"SYSTEM CRASH: {str(e)}"
        
    tools_called = list(dict.fromkeys(tools_called))
    
    result_obj = {
        "index": index,
        "question": question,
        "expected": expected_answer,
        "actual": final_output,
        "tools_called": tools_called
    }
    
    print(f"\nEXPECTED: {expected_answer}")
    print(f"TOOLS USED: {tools_called}")
    print(f"ACTUAL ANSWER:\n{final_output}")
    
    log_path = "eval_results_interactive.jsonl"
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(result_obj) + "\n")

if __name__ == "__main__":
    main()
