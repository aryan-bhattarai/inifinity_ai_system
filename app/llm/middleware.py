from collections.abc import Callable
from functools import wraps
from typing import Any

from langchain_core.messages import HumanMessage

from app.security.pipeline import SecurityPipeline
from app.validator.llm_output_validator import OutputValidator

# Initialize existing classes to preserve modularity
security_pipeline = SecurityPipeline()
output_validator = OutputValidator()


def before_agent(func: Callable) -> Callable:
    """Decorator to sanitize the initial user input at the start of the graph."""

    @wraps(func)
    def wrapper(state: dict, *args, **kwargs) -> Any:
        user_input = state.get("user_input")
        if user_input:
            result = security_pipeline.process(user_input)
            state["user_input"] = result.sanitized_input
        return func(state, *args, **kwargs)

    return wrapper


def after_agent(func: Callable) -> Callable:
    """Decorator to validate and sanitize the final output at the end of the graph."""

    @wraps(func)
    def wrapper(state: dict, *args, **kwargs) -> Any:
        messages = state.get("messages", [])
        original_prompt = state.get("user_input", "")

        if messages:
            last_msg = messages[-1]
            # Ensure it's a text response and not a tool call (though it shouldn't be at this stage)
            if (
                not getattr(last_msg, "tool_calls", None)
                and hasattr(last_msg, "content")
                and isinstance(last_msg.content, str)
                and last_msg.content
            ):
                clean_text = output_validator.sanitizeOutput(
                    last_msg.content, prompt=original_prompt
                )
                last_msg.content = clean_text

        # Run the actual node (e.g. save_memory_node) so it saves the sanitized response
        return func(state, *args, **kwargs)

    return wrapper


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
                last_human_prompt = (
                    m.content if isinstance(m.content, str) else str(m.content)
                )
                break

        if messages:
            last_msg = messages[-1]
            # Ensure it's a text response and not a tool call
            if (
                hasattr(last_msg, "content")
                and isinstance(last_msg.content, str)
                and last_msg.content
            ):
                clean_text = output_validator.sanitizeOutput(
                    last_msg.content, prompt=last_human_prompt
                )
                last_msg.content = clean_text

        return result_state

    return wrapper
