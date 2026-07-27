from typing import Any, Dict, Type, TypeVar
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

class SchemaValidationException(Exception):
    """Raised when tool arguments fail schema validation."""
    pass

class SchemaValidator:
    """Dynamic schema validator for LLM tool inputs using Pydantic."""
    
    @staticmethod
    def validate_tool_input(payload: Dict[str, Any], schema_model: Type[T]) -> T:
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
            raise SchemaValidationException(error_message) from e
