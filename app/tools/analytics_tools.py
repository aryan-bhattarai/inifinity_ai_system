from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.services.analytics_service import AnalyticsService


class ChartInput(BaseModel):
    """Input schema for generating analytics charts."""

    chart_type: Literal["bar", "line", "pie"] = Field(
        description="The type of chart: 'bar' for comparisons, 'line' for trends, 'pie' for breakdowns."
    )
    title: str = Field(
        description="A concise, descriptive title for the chart."
    )
    x_axis_labels: list[str] = Field(
        description="Labels for X-axis (or pie slices). Must be strings."
    )
    y_axis_values: list[float] = Field(
        description="Numerical values for Y-axis (or pie slices). Must align with x_axis_labels."
    )


@tool("generate_analytics_chart", args_schema=ChartInput)
def generate_analytics_chart(
    chart_type: Literal["bar", "line", "pie"],
    title: str,
    x_axis_labels: list[str],
    y_axis_values: list[float],
) -> str:
    """
    Generates a beautiful chart image and returns it for display.

    WHEN TO USE:
    - Whenever the user asks to "plot", "graph", "chart", or visually "show" data.
    - For comparisons (bar), trends over time (line), or breakdowns (pie).

    HOW TO USE:
    1. Fetch the raw data first using your other tools.
    2. Format the data into x_axis_labels and y_axis_values.
    3. Call this tool.
    """
    service = AnalyticsService()

    try:
        b64_image = service.generate_chart_base64(
            chart_type=chart_type,
            title=title,
            labels=x_axis_labels,
            values=y_axis_values,
        )

        if b64_image:
            return f"CHART_BASE64:{b64_image}"
        return "Error: Chart generation returned empty result."

    except Exception as e:
        return f"Error generating chart: {e!s}"


analytics_tools = [generate_analytics_chart]
