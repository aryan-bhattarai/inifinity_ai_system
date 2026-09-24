import json
import sys
import os
from langchain_core.messages import SystemMessage, HumanMessage
from app.llm.factory import LLMFactory
from app.config import get_settings

# Ensure UTF-8 output
sys.stdout.reconfigure(encoding='utf-8')

def main():
    log_path = "eval_results_interactive.jsonl"
    report_path = "routing_report.md"

    if not os.path.exists(log_path):
        print(f"Error: {log_path} not found. Run evaluate_interactive.py first.")
        sys.exit(1)

    print("Loading LLM Judge...")
    settings = get_settings()
    llm = LLMFactory.create_client(
        provider=settings.CLASSIFIER_LLM_PROVIDER,
        model_name=settings.CLASSIFIER_LLM_MODEL,
        api_key=settings.CLASSIFIER_LLM_API_KEY,
        temperature=0.0
    )

    JUDGE_PROMPT = """
    You are an expert routing evaluator. 
    Your job is to determine if the AI invoked the CORRECT type of tools for a given financial question.
    
    Routes mapping:
    - Current balance / specific date value -> get_metric_snapshot
    - Trends / changes over time / historical -> get_metric_trend
    - Comparisons / YoY / CAGR -> get_metric_comparison
    - Ratios (e.g. CD Ratio) -> get_ratio_snapshot or get_ratio_trend
    - Anomalies / highs / lows -> get_anomalies
    - Invalid/out of scope -> No tools needed

    Analyze the user's question and the list of tools the AI chose to call.
    Reply ONLY with "CORRECT" if the tool choice makes sense for the question intent.
    Reply ONLY with "INCORRECT" if the tool choice is wrong (e.g. using a snapshot for a trend question).
    """

    with open(log_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    correct_count = 0
    incorrect_count = 0
    details = []

    print(f"Evaluating {len(lines)} questions...")

    for i, line in enumerate(lines):
        data = json.loads(line)
        question = data.get("question", "")
        tools = data.get("tools_called", [])
        
        msg = [
            SystemMessage(content=JUDGE_PROMPT),
            HumanMessage(content=f"Question: {question}\nTools Called: {tools}")
        ]
        
        try:
            score = llm.invoke(msg).content.strip().upper()
            if "INCORRECT" in score:
                incorrect_count += 1
                details.append(f"❌ **INCORRECT**\n* Question: {question}\n* Tools Used: {tools}\n")
            else:
                correct_count += 1
                details.append(f"✅ **CORRECT**\n* Question: {question}\n* Tools Used: {tools}\n")
        except Exception as e:
            print(f"Error on question {i}: {e}")
            
        print(f"Progress: {i+1}/{len(lines)}", end="\r")

    total = correct_count + incorrect_count
    accuracy = (correct_count / total * 100) if total > 0 else 0

    # Generate Markdown Report
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# Routing Accuracy Report\n\n")
        f.write(f"**Total Questions:** {total}\n")
        f.write(f"**Correctly Routed:** {correct_count}\n")
        f.write(f"**Incorrectly Routed:** {incorrect_count}\n")
        f.write(f"**Accuracy:** {accuracy:.1f}%\n\n")
        f.write("---\n\n## Detailed Breakdown\n\n")
        for d in details:
            f.write(d + "\n")

    print(f"\n\nDone! Final Accuracy: {accuracy:.1f}%")
    print(f"Detailed report saved to {report_path}")

if __name__ == "__main__":
    main()
