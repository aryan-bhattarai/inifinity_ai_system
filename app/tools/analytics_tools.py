import json
from typing import List, Literal, Optional
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from app.services.analytics_service import AnalyticsService

class ChartInput(BaseModel):
    """Input schema for generating analytics charts."""
    chart_type: Literal["bar", "line", "pie"] = Field(
        description="The type of chart to generate: 'bar' for comparisons, 'line' for time-series trends, 'pie' for percentage breakdowns."
    )
    title: str = Field(
        description="A concise, descriptive title for the chart (e.g. 'Top 5 Branches by Deposit')."
    )
    x_axis_labels: List[str] = Field(
        description="The labels for the X-axis (or pie slices). Must be strings. E.g. ['Branch 001', 'Branch 002']."
    )
    y_axis_values: List[float] = Field(
        description="The numerical values for the Y-axis (or pie slices). Must align with x_axis_labels."
    )


@tool("generate_analytics_chart", args_schema=ChartInput)
def generate_analytics_chart(
    chart_type: Literal["bar", "line", "pie"],
    title: str,
    x_axis_labels: List[str],
    y_axis_values: List[float],
) -> str:
    """
    Generates a beautiful interactive chart and sends it directly to the user's UI.
    
    WHEN TO USE:
    - Whenever the user asks you to "plot", "graph", "chart", or visually "show" data.
    - Whenever comparing multiple branches (bar), showing trends over time (line), or showing breakdowns (pie).
    
    HOW TO USE:
    1. You MUST fetch the raw data first using your other database tools.
    2. Format the data into the x_axis_labels and y_axis_values lists.
    3. Call this tool.
    
    NOTE: You DO NOT need to output the raw numbers in your text response if you generate a chart.
    """
    service = AnalyticsService()
    
    # We use a hardcoded thread_id here for now, but we will pass it dynamically if needed.
    # In LangChain tools, getting the config/thread_id directly inside the tool requires some context injection.
    # We will grab the thread_id from the RunnableConfig context.
    from langchain_core.runnables import RunnableConfig
    from langchain_core.runnables.config import get_config_list
    
    try:
        # Hack to get thread_id inside a tool (if run inside a graph config)
        import contextvars
        thread_id = "streamlit_user" # default fallback
        
        # We will implement a simpler way to pass thread_id by expecting it in the frontend.
        # Streamlit user is always "streamlit_user" for this demo, but we should make it dynamic.
        # Actually, let's just use a hardcoded ID for single-user streamlit, or extract from redis if needed.
        pass
    except Exception:
        thread_id = "streamlit_user"
        
    # Temporary fallback for thread_id
    thread_id = "streamlit_user" 

    return service.generate_and_store_chart(
        thread_id=thread_id,
        chart_type=chart_type,
        title=title,
        labels=x_axis_labels,
        values=y_axis_values
    )

analytics_tools = [generate_analytics_chart]
