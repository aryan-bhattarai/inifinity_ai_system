from llm_guard import scan_output

from llm_guard.output_scanners import BanCode, FactualConsistency, Relevance, Sensitive


class OutputPipeline:
    def __init__(self):
        print("Initializing LLM Guard output scanners...")

        self.scanners = [
            Relevance(threshold=0.5),
            BanCode(),
            Sensitive(redact=True),
            # FactualConsistency(threshold=0.5),
        ]

        print(f"Initialized {len(self.scanners)}" "output scanners.")

    def scan(self, prompt: str, output: str):
        sanitized_output, results_valid, results_score = scan_output(
            self.scanners,
            prompt,
            output,
        )

        failed_scanners = [name for name, valid in results_valid.items() if not valid]

        allowed = len(failed_scanners) == 0

        if allowed:
            reason = ""
        else:
            reason = "Output rejected by: " + ", ".join(failed_scanners)

        return {
            "allowed": allowed,
            "sanitized_text": sanitized_output,
            "reason": reason,
            "scanner_results": results_valid,
            "risk_scores": results_score,
        }
