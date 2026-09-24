import os
import pandas as pd
import json
from dotenv import load_dotenv
from langsmith import Client

# Load environment variables (LANGCHAIN_API_KEY, LANGCHAIN_PROJECT, etc.)
load_dotenv()

# Configuration
PROJECT_NAME = os.getenv("LANGCHAIN_PROJECT", "test003")
OUTPUT_EXCEL_PATH = r"C:\Users\aryan\OneDrive\Documents\infodev docs\langsmith_trace_analysis_test.xlsx"

def safe_json(obj):
    if not obj:
        return ""
    try:
        return json.dumps(obj, ensure_ascii=False)
    except:
        return str(obj)

def main():
    print(f"Connecting to LangSmith Project: {PROJECT_NAME}...")
    client = Client()
    
    # Fetch root runs (execution_order=1 indicates the top-level trace/graph execution)
    print("Fetching root traces. This might take a moment depending on the volume...")
    root_runs = list(client.list_runs(project_name=PROJECT_NAME, execution_order=1, error=False))
    
    # Also fetch error runs if you want to see failed traces (like the 403s)
    error_runs = list(client.list_runs(project_name=PROJECT_NAME, execution_order=1, error=True))
    all_root_runs = root_runs + error_runs

    report_data = []

    for idx, run in enumerate(all_root_runs):
        print(f"Processing trace {idx + 1}/{len(all_root_runs)}: {run.id}")
        
        # 1. Extract Question
        question = "Unknown"
        if run.inputs:
            # LangGraph stores inputs typically in user_input or messages
            question = run.inputs.get("user_input", run.inputs.get("messages", "Unknown"))
            
            # Formatting cleanup if it's a list/dict
            if isinstance(question, list) and len(question) > 0:
                if isinstance(question[-1], dict) and "content" in question[-1]:
                    question = question[-1]["content"]

        # 2. Extract Latency
        latency = None
        if run.end_time and run.start_time:
            latency = (run.end_time - run.start_time).total_seconds()

        # 3. Fetch child runs to calculate tokens, cost, and execution order
        child_runs = list(client.list_runs(project_name=PROJECT_NAME, trace_id=run.id))
        
        # Sort child runs by their dotted_order to get the exact chronological execution path
        child_runs.sort(key=lambda x: x.dotted_order if x.dotted_order else "")

        llm_calls = 0
        total_tokens = 0
        total_cost = 0.0
        execution_order = []
        intent_classifier_output = ""

        for child in child_runs:
            # Aggregate LLM calls
            if child.run_type == "llm":
                llm_calls += 1
            
            # Aggregate Tokens and Cost (these are usually populated on the child LLM runs)
            if hasattr(child, 'total_tokens') and child.total_tokens:
                total_tokens += child.total_tokens
            if hasattr(child, 'total_cost') and child.total_cost:
                total_cost += float(child.total_cost)

            # Build Execution Order (filtering out internal LangChain noise to keep it readable)
            ignore_names = ["LangGraph", "RunnableSequence", "ChannelRead", "ChannelWrite", "PregelLoop", "invoke"]
            if child.name and child.name not in ignore_names:
                execution_order.append(child.name)
                
            # EXTRACT SPECIFIC NODE OUTPUTS
            if child.name == "intent_classifier_node":
                intent_classifier_output = safe_json(child.outputs)

        # Fallback: Sometimes LangSmith aggregates tokens/cost at the root level depending on SDK version
        if total_tokens == 0 and hasattr(run, 'total_tokens') and run.total_tokens:
            total_tokens = run.total_tokens
        if total_cost == 0.0 and hasattr(run, 'total_cost') and run.total_cost:
            total_cost = float(run.total_cost)

        # Build the core dictionary
        row = {
            "Trace ID": str(run.id),
            "Trace URL": run.url if hasattr(run, 'url') else "",
            "Start Time": run.start_time.strftime("%Y-%m-%d %H:%M:%S") if run.start_time else "N/A",
            "End Time": run.end_time.strftime("%Y-%m-%d %H:%M:%S") if run.end_time else "N/A",
            "Status": "Error" if run.error else "Success",
            "Error Message": str(run.error) if run.error else "",
            "Question (Extracted)": str(question),
            "Latency (Seconds)": latency,
            "Intent Classifier Output": intent_classifier_output,  # <-- NEW COLUMN HERE
            "Execution Order": " -> ".join(execution_order),
            "LLM Call Count": llm_calls,
            "Total Tokens": total_tokens,
            "Total Cost ($)": total_cost,
            "Raw Inputs": safe_json(run.inputs),
            "Raw Outputs": safe_json(run.outputs),
            "Metadata (Extra)": safe_json(run.extra),
            "Tags": safe_json(run.tags)
        }
        
        # Dynamically grab absolutely EVERYTHING else on the run object as fallback
        run_dict = run.dict() if hasattr(run, "dict") else run.__dict__
        for k, v in run_dict.items():
            if k not in ["id", "url", "start_time", "end_time", "error", "inputs", "outputs", "extra", "tags"]:
                col_name = f"Raw_{k}"
                if isinstance(v, (dict, list)):
                    row[col_name] = safe_json(v)
                else:
                    row[col_name] = str(v)

        report_data.append(row)

    # Generate DataFrame and Save to Excel
    if not report_data:
        print("No traces found in this project.")
        return

    df = pd.DataFrame(report_data)
    
    # Sort by start time descending
    df = df.sort_values(by="Start Time", ascending=False)
    
    print(f"Saving report to {OUTPUT_EXCEL_PATH}...")
    try:
        df.to_excel(OUTPUT_EXCEL_PATH, index=False)
        print("Successfully generated Excel report!")
    except ImportError:
        print("ERROR: Missing Excel dependency. Please run: pip install openpyxl")
    except Exception as e:
        print(f"Failed to save Excel file: {e}")

if __name__ == "__main__":
    main()
