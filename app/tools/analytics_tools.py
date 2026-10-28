"""LangChain chart tool exposed to the LLM.

Tool layer. Defines ``generate_analytical_chart``, an ``@tool`` that turns series data the
model has already fetched into an SVG through ``GraphFactory`` and returns it as a string
prefixed with ``CHART_SVG:``. Failures are returned as ``Error ...`` strings instead of
raising. ``analytics_tools`` is the exported list. The tool needs no user context because
it plots only data passed in by the model.

Depends on:
    - ``app.plotting.graph_factory``: renders the SVG.
    - ``langchain_core.tools`` and ``pydantic``: tool and argument schemas.

Used by:
    - ``app.agent.nodes.*_executor_node`` and ``report_orchestrator_node``: bind the tool.
    - ``app.tools``: combined into ``all_tools``.

Notes:
    - Docstrings of the tool and of ``ChartInput`` are sent to the LLM as descriptions. Do
      not change them without re-testing model behaviour.
"""

from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.plotting.graph_factory import GraphFactory


class ChartSeries(BaseModel):
    name: str = Field(description="Name of the series (e.g., 'Branch A', 'Total Deposits')")
    x: list[str] = Field(description="X-axis values (categories or dates)")
    y: list[float] = Field(description="Y-axis numerical values")


class ChartInput(BaseModel):
    """Input schema for generating analytics charts."""

    chart_type: Literal["bar", "line", "pie", "scatter"] = Field(
        description="The type of chart: 'bar' for comparisons, 'line' for trends, 'pie' for breakdowns, 'scatter' for distribution."
    )
    title: str = Field(description="A concise, descriptive title for the chart.")
    x_label: str = Field(description="Label for the X-axis (e.g., 'Date', 'Branch')")
    y_label: str = Field(description="Label for the Y-axis (e.g., 'Amount in Rs', 'Percentage')")
    series: list[ChartSeries] = Field(
        description="List of data series to plot. Allows comparing multiple datasets on the same chart."
    )


@tool("generate_analytical_chart", args_schema=ChartInput)
def generate_analytical_chart(
    chart_type: Literal["bar", "line", "pie", "scatter"],
    title: str,
    x_label: str,
    y_label: str,
    series: list[ChartSeries],
) -> str:
    """
    Generates a high-quality SVG chart and returns it for display.

    WHEN TO USE:
    - Whenever the user asks to "plot", "graph", "chart", or visually "show" data.
    - Whenever the user asks to compare multiple branches, metrics, or timeframes visually.

    HOW TO USE:
    1. Fetch the raw data first using copomis tools.
    2. Format the data into one or more ChartSeries (e.g., one series per branch).
    3. Call this tool to generate the chart.
    """
    try:
        payload = {
            "chart_type": chart_type,
            "title": title,
            "x_label": x_label,
            "y_label": y_label,
            "series": [s.dict() for s in series],
        }

        svg_string = GraphFactory.create_chart(payload)

        if svg_string:
            return f"CHART_SVG:{svg_string}"
        return "Error: Chart generation returned empty result."

    except Exception as e:
        return f"Error generating chart: {e!s}"


analytics_tools = [generate_analytical_chart]
