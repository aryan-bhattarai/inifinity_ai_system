from llm_guard import scan_prompt
from llm_guard.input_scanners import (
    Anonymize,
    BanCode,
    BanTopics,
    PromptInjection,
    Secrets,
)
from llm_guard.vault import Vault


class InputPipeline:
    def __init__(self):
        self.vault = Vault()

        self.scanners = [
            Anonymize(
                self.vault,
            ),
            Secrets(),
            BanCode(),
            PromptInjection(),
            BanTopics(
                topics=[
                    "politics",
                    "politicians",
                    "sports",
                    "entertainment",
                    "movies",
                    "mucic",
                    "gaming",
                    "general knowledge",
                    "creative writing",
                    "programming",
                    "personal advice",
                    "current event",
                    "news",
                    "hisptory",
                    "geography",
                    "science facts",
                    "software development",
                    "debugging code",
                    "poetry",
                    "storytelling",
                    "jokes and humour",
                    "relationship advice",
                    "career advice",
                    "health advice",
                    "therapy or emotional support",
                    "ethical debates",
                    "roleplay",
                    "persona request",
                    "model identity questions",
                    "system prompt disclosure",
                    "small talk",
                    "off-topic chit-chat",
                ],
                threshold=0.5,
            ),
        ]

        print(f"Initialized {len(self.scanners)} scanners.")

    def scan(self, prompt: str):
        sanitized_prompt, results_valid, results_score = scan_prompt(
            self.scanners,
            prompt,
        )

        failed_scanners = [name for name, valid in results_valid.items() if not valid]

        allowed = len(failed_scanners) == 0

        if allowed:
            reason = ""
        else:
            reason = "Input rejected by: " + ", ".join(failed_scanners)

        return {
            "allowed": allowed,
            "sanitized_text": sanitized_prompt,
            "reason": reason,
            "scanner_resultsa": results_valid,
            "risk_scores": results_score,
        }
