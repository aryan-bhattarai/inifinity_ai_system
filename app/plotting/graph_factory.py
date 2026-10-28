"""Chart rendering: converts a chart payload into an SVG string using Plotly.

``GraphFactory.create_chart`` accepts a dict with ``chart_type`` (``line`` default, ``bar``,
``scatter`` or ``pie``), ``title``, ``x_label``, ``y_label`` and ``series`` (a list of
``{"name", "x", "y"}``). It builds a Plotly figure and exports an 800x500 SVG with the
``plotly_white`` template. Pie charts use only the first series, clamp negative or missing values
to 0 and return ``None`` if all values are 0. Any failure (no series, bad data, missing image
export engine) is logged and returns ``None`` instead of raising, so a chart problem never breaks
the answer.

Depends on:
    - ``app.logger.console``: ``ConsoleLogger`` for error logging.
    - ``plotly``: figure construction and static image export (needs an engine such as kaleido).

Used by:
    - ``app.tools.analytics_tools``: renders charts requested by the analytics tools.

Notes:
    - The payload comes from the LLM and tool layer; it is only used as plot data and is never
      executed, but callers should treat the returned SVG as untrusted when embedding it.
"""

from typing import Any

import plotly.graph_objects as go
import plotly.io as pio

from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="GraphFactory")


class GraphFactory:
    """Generates SVG charts using Plotly."""

    @classmethod
    def create_chart(cls, payload: dict[str, Any]) -> str | None:
        """Render ``payload`` to an SVG string.

        Args:
            payload: Chart description with ``chart_type``, ``title``, ``x_label``, ``y_label``
                and ``series``.

        Returns:
            SVG markup, or ``None`` if there is no data or rendering failed.
        """
        try:
            chart_type = payload.get("chart_type", "line").lower()
            title = payload.get("title", "Chart")
            x_label = payload.get("x_label", "")
            y_label = payload.get("y_label", "")
            series = payload.get("series", [])

            if not series:
                logger.error("No series data provided for chart.")
                return None

            fig = go.Figure()

            for i, s in enumerate(series):
                name = s.get("name", f"Series {i + 1}")
                x_vals = s.get("x", [])
                y_vals = s.get("y", [])

                if chart_type == "pie":
                    labels = [str(x) for x in x_vals]
                    safe_sizes = [max(0, float(val) if val is not None else 0) for val in y_vals]
                    if sum(safe_sizes) == 0:
                        return None
                    fig.add_trace(go.Pie(labels=labels, values=safe_sizes, name=name))
                    break  # Pie charts typically use only one series
                elif chart_type == "bar":
                    fig.add_trace(go.Bar(x=x_vals, y=y_vals, name=name))
                elif chart_type == "scatter":
                    fig.add_trace(go.Scatter(x=x_vals, y=y_vals, mode="markers", name=name))
                else:
                    fig.add_trace(go.Scatter(x=x_vals, y=y_vals, mode="lines+markers", name=name))

            fig.update_layout(
                title=title,
                xaxis_title=x_label,
                yaxis_title=y_label,
                barmode="group",
                template="plotly_white",
                margin=dict(l=40, r=40, t=50, b=40),
            )

            svg_bytes = pio.to_image(fig, format="svg", width=800, height=500)
            return svg_bytes.decode("utf-8")

        except Exception as e:
            logger.error(f"Failed to generate chart: {e}")
            return None
