"""Server-side chart rendering that returns base64-encoded PNG images.

Defines ``BaseChartGenerator`` (abstract strategy that builds a matplotlib figure) with bar,
line and donut-style pie implementations, and ``AnalyticsService.generate_chart_base64`` that
picks a generator by chart type, renders it to an in-memory PNG and returns the base64 text. An
unsupported chart type or any rendering error is logged and returns an empty string, never an
exception. It uses the non-interactive ``Agg`` backend and closes figures after rendering to
free memory. It handles already-computed numbers only and never touches the database.

Depends on:
    - ``app.logger.console``: ``ConsoleLogger``.
    - ``matplotlib``: figure rendering (``Agg`` backend).

Used by:
    - No importers found in ``app/``, ``tests/``, ``scripts/`` or ``streamlit_app.py``;
      charts in the app are produced by ``app.plotting``.

Notes:
    - ``pyplot`` keeps global state and is not thread-safe; avoid concurrent use.
"""

import base64
import io
from abc import ABC, abstractmethod

import matplotlib
import matplotlib.pyplot as plt

from app.logger.console import ConsoleLogger

# Use non-interactive backend for speed — no GUI needed
matplotlib.use("Agg")

logger = ConsoleLogger(name="Analytics_Service")


class BaseChartGenerator(ABC):
    """Abstract base class for all chart generators."""

    @abstractmethod
    def generate(self, title: str, labels: list[str], values: list[float], **kwargs) -> plt.Figure:
        """Generates a matplotlib Figure."""


class BarChartGenerator(BaseChartGenerator):
    """Vertical bar chart with value labels on each bar."""

    def generate(self, title: str, labels: list[str], values: list[float], **kwargs) -> plt.Figure:
        """Build a bar chart figure."""
        fig, ax = plt.subplots(figsize=(10, 6))
        bars = ax.bar(labels, values, color="#3b82f6", edgecolor="white", linewidth=0.5)
        ax.set_title(title, fontsize=14, fontweight="bold", pad=15)
        ax.set_ylabel("Values", fontsize=11)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.tick_params(axis="x", rotation=45)
        # Add value labels on bars
        for bar, val in zip(bars, values):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height(),
                f"{val:,.0f}",
                ha="center",
                va="bottom",
                fontsize=9,
            )
        fig.tight_layout()
        return fig


class LineChartGenerator(BaseChartGenerator):
    """Line chart with markers and a light fill under the line."""

    def generate(self, title: str, labels: list[str], values: list[float], **kwargs) -> plt.Figure:
        """Build a line chart figure."""
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.plot(labels, values, color="#10b981", linewidth=2.5, marker="o", markersize=6)
        ax.fill_between(labels, values, alpha=0.1, color="#10b981")
        ax.set_title(title, fontsize=14, fontweight="bold", pad=15)
        ax.set_ylabel("Values", fontsize=11)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.tick_params(axis="x", rotation=45)
        ax.grid(axis="y", alpha=0.3)
        fig.tight_layout()
        return fig


class PieChartGenerator(BaseChartGenerator):
    """Donut-style pie chart with percentage labels."""

    def generate(self, title: str, labels: list[str], values: list[float], **kwargs) -> plt.Figure:
        """Build a pie chart figure."""
        fig, ax = plt.subplots(figsize=(8, 8))
        colors = plt.cm.Set3.colors[: len(labels)]
        wedges, texts, autotexts = ax.pie(
            values,
            labels=labels,
            autopct="%1.1f%%",
            colors=colors,
            pctdistance=0.85,
            startangle=90,
        )
        # Draw center circle for donut effect
        centre_circle = plt.Circle((0, 0), 0.55, fc="white")
        ax.add_artist(centre_circle)
        ax.set_title(title, fontsize=14, fontweight="bold", pad=20)
        fig.tight_layout()
        return fig


class AnalyticsService:
    """
    Generates charts using matplotlib with Agg backend for maximum speed.
    Returns base64-encoded PNG images for direct embedding in responses.
    """

    def __init__(self):
        # Registry mapping chart types to their concrete implementations
        self._generators: dict[str, BaseChartGenerator] = {
            "bar": BarChartGenerator(),
            "line": LineChartGenerator(),
            "pie": PieChartGenerator(),
        }

    def generate_chart_base64(
        self,
        chart_type: str,
        title: str,
        labels: list[str],
        values: list[float],
    ) -> str:
        """
        Generates a chart and returns it as a base64-encoded PNG string.
        Fast path: matplotlib Agg → in-memory buffer → base64 → done.
        """
        generator = self._generators.get(chart_type.lower())
        if not generator:
            logger.error(f"Unsupported chart type: {chart_type}")
            return ""

        try:
            fig = generator.generate(title, labels, values)

            # Render to in-memory PNG buffer (~50ms)
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
            plt.close(fig)  # Free memory immediately
            buf.seek(0)

            # Base64 encode for transport
            b64_str = base64.b64encode(buf.read()).decode("utf-8")
            buf.close()

            logger.info(
                "Chart generated successfully",
                metadata={"type": chart_type, "size_bytes": len(b64_str)},
            )
            return b64_str

        except Exception as e:
            logger.error("Failed to generate chart", metadata={"error": str(e)})
            plt.close("all")  # Cleanup on error
            return ""
