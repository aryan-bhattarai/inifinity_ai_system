from typing import Any

from app.agent.state import AgentState
from app.config import get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LangGraph_nodes")
MAX_RETRIES = get_settings().MAX_TOOL_RETIRES


def result_validator_node(state: AgentState) -> dict[str, Any]:
    """
    Validates tool execution results for sanity before presenting to user.
    Checks for empty results, suspiciously large values, and stock/flow errors.
    """
    messages = state.get("messages", [])
    execution_error = None
    validation_notes: list[str] = []

    if not messages:
        return {"tool_retries": state.get("tool_retries", 0)}

    # Check the most recent ToolMessage(s) for issues
    from langchain_core.messages import ToolMessage

    recent_tool_msgs = []
    for msg in reversed(messages):
        if isinstance(msg, ToolMessage):
            recent_tool_msgs.append(msg)
        elif recent_tool_msgs:
            break  # Stop once we've passed the tool messages

    if not recent_tool_msgs:
        return {}

    import json

    all_empty = True
    for tool_msg in recent_tool_msgs:
        content = tool_msg.content
        try:
            parsed = json.loads(content)

            # Check for error responses
            if isinstance(parsed, dict) and "error" in parsed:
                execution_error = parsed["error"]
                validation_notes.append(f"Tool error: {execution_error}")
                continue

            # Check for empty results
            if isinstance(parsed, list) and len(parsed) > 0:
                all_empty = False

                # Sanity check: flag suspiciously large percentage changes
                for row in parsed:
                    if isinstance(row, dict):
                        for key, val in row.items():
                            if "pct" in key.lower() and val is not None:
                                try:
                                    pct_val = float(val)
                                    if abs(pct_val) > 500:
                                        validation_notes.append(
                                            f"Warning: {key} shows {pct_val:.1f}% change — verify data integrity."
                                        )
                                except (ValueError, TypeError):
                                    pass

            elif isinstance(parsed, dict) and len(parsed) > 0:
                all_empty = False

        except (json.JSONDecodeError, TypeError):
            # Not JSON, could be a success message string or an error string
            if content:
                if "Error" not in content and "ERROR" not in content:
                    all_empty = False
                else:
                    execution_error = content
                    validation_notes.append(f"Tool error (text): {execution_error}")

    if all_empty and not execution_error:
        validation_notes.append(
            "No data was returned for the specified query parameters."
        )

    # Log validation results
    if validation_notes:
        logger.info(
            "Result validation notes",
            metadata={"notes": validation_notes},
        )

    # Always increment the total tool call counter (success or failure)
    # This acts as an absolute budget to prevent token snowballing
    total = state.get("total_tool_calls", 0) + 1

    # If there was a tool execution error OR an empty result, also increment error retry count
    if (execution_error or all_empty) and state.get("tool_retries", 0) < MAX_RETRIES:
        return {
            "tool_retries": state.get("tool_retries", 0) + 1,
            "total_tool_calls": total,
        }

    return {"total_tool_calls": total}
