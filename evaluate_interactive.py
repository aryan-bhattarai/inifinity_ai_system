import json
import os
import sys
import time

from langchain_core.messages import HumanMessage, AIMessage
from app.agent.graph import build_graph

def main():
    data_path = r"C:\Users\aryan\OneDrive\Documents\infodev docs\artifacts\query_results_cleaned.json"
    log_path = "eval_results_interactive.jsonl"
    report_path = "evaluation_report_interactive.md"
    
    # Load dataset
    if not os.path.exists(data_path):
        print(f"Dataset not found at {data_path}")
        sys.exit(1)
        
    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    # Determine starting index based on existing logs
    start_index = 0
    if os.path.exists(log_path):
        with open(log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
            if lines:
                last_line = json.loads(lines[-1])
                start_index = last_line.get("index", -1) + 1
                
    if start_index >= len(data):
        print("All questions have been evaluated!")
        sys.exit(0)
        
    print(f"Resuming from question {start_index + 1} of {len(data)}...")
    graph = build_graph()
    
    # Process loop
    for index in range(start_index, len(data)):
        item = data[index]
        question = item.get("question", "")
        expected_answer = item.get("answer", "")
        if not expected_answer:
            expected_answer = item.get("Query", "N/A")
            
        print("\n" + "="*50)
        print(f"--- QUESTION {index + 1}/{len(data)} ---")
        print(f"Q: {question}")
        print("="*50)
        
        inputs = {
            "user_input": question,
            "messages": [HumanMessage(content=question)]
        }
        
        # Provide a unique thread_id for every question to isolate Redis memory
        config = {"configurable": {"thread_id": f"eval_q_{index}"}}
        
        tools_called = []
        try:
            print("Invoking AI... (Please wait)")
            res = graph.invoke(inputs, config=config)
            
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
        
        # Save to JSONL
        result_obj = {
            "index": index,
            "question": question,
            "expected": expected_answer,
            "actual": final_output,
            "tools_called": tools_called
        }
        
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(result_obj) + "\n")
            
        # Update Markdown Report
        processed_count = index + 1
        with open(report_path, "w", encoding="utf-8") as f:
            f.write("# Interactive Evaluation Report\n\n")
            f.write(f"**Total Questions Processed:** {processed_count} / {len(data)}\n\n")
            f.write("## Latest Run\n")
            f.write(f"**Q{index+1}:** {question}\n\n")
            f.write(f"**Tools Called:** {', '.join(tools_called) if tools_called else 'None'}\n\n")
            f.write(f"**AI Response:**\n{final_output}\n\n")
            f.write(f"**Expected:**\n{expected_answer}\n\n")
            
        # Print results to terminal
        print(f"\nEXPECTED:\n{expected_answer}")
        print(f"\nTOOLS USED: {tools_called}")
        print(f"\nACTUAL ANSWER:\n{final_output}")
        print("-" * 50)
        
        # Pause for 5 seconds automatically instead of waiting for user input
        print(f"\n[Question {index+1} completed] Waiting 5 seconds before continuing to the next question... (Press Ctrl+C to stop)")
        time.sleep(5)

if __name__ == "__main__":
    main()
