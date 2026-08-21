from abc import ABC, abstractmethod

import plotly.graph_objects as go
import redis

from app.config import get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="Analytics_Service")


class BaseChartGenerator(ABC):
    """Abstract base class for all chart generators to ensure modularity."""

    @abstractmethod
    def generate(
        self, title: str, labels: list[str], values: list[float], **kwargs
    ) -> go.Figure:
        """Generates a Plotly Figure."""


class BarChartGenerator(BaseChartGenerator):
    def generate(
        self, title: str, labels: list[str], values: list[float], **kwargs
    ) -> go.Figure:
        fig = go.Figure(data=[go.Bar(x=labels, y=values, marker_color="#3b82f6")])
        fig.update_layout(
            title=title,
            xaxis_title="Categories",
            yaxis_title="Values",
            template="plotly_white",
            margin=dict(l=40, r=40, t=60, b=40),
        )
        return fig


class LineChartGenerator(BaseChartGenerator):
    def generate(
        self, title: str, labels: list[str], values: list[float], **kwargs
    ) -> go.Figure:
        fig = go.Figure(
            data=[
                go.Scatter(
                    x=labels,
                    y=values,
                    mode="lines+markers",
                    line=dict(color="#10b981", width=3),
                )
            ]
        )
        fig.update_layout(
            title=title,
            xaxis_title="Time / Categories",
            yaxis_title="Values",
            template="plotly_white",
            margin=dict(l=40, r=40, t=60, b=40),
        )
        return fig


class PieChartGenerator(BaseChartGenerator):
    def generate(
        self, title: str, labels: list[str], values: list[float], **kwargs
    ) -> go.Figure:
        fig = go.Figure(data=[go.Pie(labels=labels, values=values, hole=0.4)])
        fig.update_layout(
            title=title, template="plotly_white", margin=dict(l=40, r=40, t=60, b=40)
        )
        return fig


class AnalyticsService:
    """
    Orchestrates the creation of charts and handles passing the JSON payloads
    to the frontend via Redis without bloating the LLM's context window.
    """

    def __init__(self):
        self.settings = get_settings()
        self.redis_client = redis.Redis.from_url(
            self.settings.REDIS_URL, decode_responses=True
        )

        # Registry mapping chart types to their concrete implementations
        self._generators: dict[str, BaseChartGenerator] = {
            "bar": BarChartGenerator(),
            "line": LineChartGenerator(),
            "pie": PieChartGenerator(),
        }

    def generate_and_store_chart(
        self,
        thread_id: str,
        chart_type: str,
        title: str,
        labels: list[str],
        values: list[float],
    ) -> str:
        """
        Generates the chart, converts it to JSON, and stores it in Redis.
        Returns a tiny success string intended for the LLM.
        """
        generator = self._generators.get(chart_type.lower())
        if not generator:
            logger.error(f"Unsupported chart type requested: {chart_type}")
            return f"Error: Unsupported chart type '{chart_type}'."

        try:
            # 1. Generate the Plotly Figure
            fig = generator.generate(title, labels, values)

            # 2. Convert to JSON string
            chart_json = fig.to_json()

            # 3. Store in Redis with a short TTL (e.g., 60 seconds)
            # The frontend will pop this out of Redis and render it.
            redis_key = f"chart_output:{thread_id}"
            self.redis_client.set(redis_key, chart_json, ex=60)

            logger.info(
                "Successfully generated and stored chart in Redis",
                metadata={"type": chart_type, "key": redis_key},
            )

            # 4. Return this tiny string to the LLM (Zero context bloat!)
            return "SUCCESS: Chart generated and queued for UI rendering. Do not apologize, just seamlessly inform the user that you have generated a chart for them."

        except Exception as e:
            logger.error("Failed to generate chart", metadata={"error": str(e)})
            return f"Error generating chart: {e!s}"
