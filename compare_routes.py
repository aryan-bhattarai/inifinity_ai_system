import json
import sys

def get_tool_names(tools):
    if not tools:
        return set()
    if isinstance(tools[0], dict):
        return set(t.get("name") for t in tools)
    return set(tools)

def main():
    print("Loading datasets...")
    try:
        with open("eval_run_results_replaced_today.json", "r", encoding="utf-8") as f:
            ground_truth = json.load(f)
    except Exception as e:
        print("Failed to load ground truth:", e)
        return

    gt_map = {item["original_question"]: item for item in ground_truth}

    try:
        with open("eval_results_interactive.jsonl", "r", encoding="utf-8") as f:
            laya_lines = f.readlines()
    except Exception as e:
        print("Failed to load Laya results:", e)
        return

    correct = 0
    incorrect = 0
    mismatches = []

    for line in laya_lines:
        laya_item = json.loads(line)
        q = laya_item["question"]
        laya_tools = get_tool_names(laya_item.get("tools_called", []))

        # Ground truth matching
        if q not in gt_map:
            print(f"Warning: Could not find ground truth for question: {q}")
            continue

        gt_tools = get_tool_names(gt_map[q].get("tools_called", []))
        
        # Determine correctness by tool set equivalence
        if laya_tools == gt_tools:
            correct += 1
        else:
            incorrect += 1
            mismatches.append({
                "question": q,
                "expected_tools": list(gt_tools),
                "laya_tools": list(laya_tools),
                "expected_route": gt_map[q].get("route", "unknown")
            })

    total = correct + incorrect
    acc = (correct / total) * 100 if total > 0 else 0

    print(f"\n--- ROUTING EVALUATION REPORT ---")
    print(f"Total Questions Evaluated: {total}")
    print(f"Correctly Routed (Exact Tool Match): {correct}")
    print(f"Incorrectly Routed: {incorrect}")
    print(f"Overall Routing Accuracy: {acc:.2f}%\n")

    if mismatches:
        print("--- MISMATCH DETAILS (First 5) ---")
        for m in mismatches[:5]:
            print(f"Q: {m['question']}")
            print(f"   Expected Route: {m['expected_route']}")
            print(f"   Expected Tools: {m['expected_tools']}")
            print(f"   Laya Tools:     {m['laya_tools']}")
            print("-" * 50)

    # Write report
    report_path = "laya_routing_accuracy_report.md"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# Laya Routing Evaluation Report\n\n")
        f.write(f"- **Total Questions Evaluated:** {total}\n")
        f.write(f"- **Correctly Routed (Tool Match):** {correct}\n")
        f.write(f"- **Incorrectly Routed:** {incorrect}\n")
        f.write(f"- **Overall Routing Accuracy:** {acc:.2f}%\n\n")
        
        f.write("## Mismatches\n\n")
        for m in mismatches:
            f.write(f"**Q:** {m['question']}\n")
            f.write(f"- **Expected Route (Old System):** {m['expected_route']}\n")
            f.write(f"- **Expected Tools:** {m['expected_tools']}\n")
            f.write(f"- **Laya Tools:** {m['laya_tools']}\n\n")
            
    print(f"\nFull detailed report saved to {report_path}")

if __name__ == "__main__":
    main()
