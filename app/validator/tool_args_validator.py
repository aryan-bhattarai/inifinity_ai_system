from typing import Any, Dict, Type, TypeVar, Optional
from pydantic import BaseModel, ValidationError
from app.validator.models import SchemaValidationException
from app.logger.base import Logger
from app.logger.console import ConsoleLogger

T = TypeVar("T", bound=BaseModel)


class SchemaValidator:
    """Dynamic schema validator for LLM tool inputs using Pydantic."""

    def __init__(self, logger: Optional[Logger] = None):
        self.logger = ConsoleLogger(name="Tools_Schema_Validator")
    
    def validate_tool_input(self, payload: Dict[str, Any], schema_model: Type[T]) -> T:
        """
        Validates an arbitrary JSON payload against a dynamic Pydantic schema.
        Raises SchemaValidationException if validation fails.
        """
        try:
            # model_validate is the Pydantic v2 standard
            return schema_model.model_validate(payload)
        except ValidationError as e:
            # Format the error into a clean, LLM-friendly string to feed back for self-correction
            error_details = []
            for err in e.errors():
                loc = ".".join([str(x) for x in err.get("loc", [])])
                msg = err.get("msg", "")
                error_details.append(f"Field '{loc}': {msg}")
            
            error_message = "Tool input validation failed:\n- " + "\n- ".join(error_details)
            self.logger.debug(message="Tool input validation failed", metadata="\n- ".join(error_details))            
            raise SchemaValidationException(error_message) from e
