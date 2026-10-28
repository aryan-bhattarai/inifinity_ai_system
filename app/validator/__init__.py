"""Package for validating and sanitizing LLM output before it reaches the user.

Exposes ``OutputValidator`` (llm_output_validator.py), which checks that an LLM response is a
non-empty string and runs it through the LLM Guard output scan. models.py defines
``APIResponseData`` and ``SchemaValidationException`` helper types.

Depends on:
    - ``app.validator.llm_output_validator``: ``OutputValidator`` re-export.

Used by:
    - ``tests/test_output_validator.py``: imports ``OutputValidator`` from this package.
    - Production code imports ``app.validator.llm_output_validator`` directly.
"""

from app.validator.llm_output_validator import OutputValidator

__all__ = [
    "OutputValidator",
]
