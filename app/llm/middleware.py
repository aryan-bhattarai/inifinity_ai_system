from functools import wraps
from typing import Any, Callable, Dict
from langchain_core.messages import HumanMessage
from app.security.pipeline import SecurityPipeline
from app.validator.llm_output_validator import OutputValidator
from app.metrics.collector import MetricsCollector
from app.metrics.token_budget import TokenBudgetService
from app.llm.service import LLMService

# Initialize existing classes to preserve modularity
security_pipeline = SecurityPipeline()
output_validator = OutputValidator()

def before_model(func: Callable) -> Callable:
    """Decorator to sanitize input and redact PII before the model node runs."""
    @wraps(func)
    def wrapper(state: dict, *args, **kwargs) -> Any:
        messages = state.get("messages", [])
        if messages:
            # Check the last message added by the user
            last_msg = messages[-1]
            if isinstance(last_msg, HumanMessage) and hasattr(last_msg, "content"):
                if isinstance(last_msg.content, str):
                    result = security_pipeline.process(last_msg.content)
                    # Mutate the prompt directly before LLM sees it
                    last_msg.content = result.sanitized_input
                    
        return func(state, *args, **kwargs)
    return wrapper

def after_model(func: Callable) -> Callable:
    """Decorator to validate and sanitize output after the model node runs."""
    @wraps(func)
    def wrapper(state: dict, *args, **kwargs) -> Any:
        # Run the actual node first
        result_state = func(state, *args, **kwargs)
        
        # Now sanitize the new output
        messages = result_state.get("messages", [])
        original_messages = state.get("messages", [])
        
        # Find the last human message to use as the original prompt context
        last_human_prompt = ""
        for m in reversed(original_messages):
            if isinstance(m, HumanMessage) and hasattr(m, "content"):
                last_human_prompt = m.content if isinstance(m.content, str) else str(m.content)
                break
                
        if messages:
            last_msg = messages[-1]
            # Ensure it's a text response and not a tool call
            if hasattr(last_msg, "content") and isinstance(last_msg.content, str) and last_msg.content:
                clean_text = output_validator.sanitizeOutput(last_msg.content, prompt=last_human_prompt)
                last_msg.content = clean_text
                
        return result_state
    return wrapper
