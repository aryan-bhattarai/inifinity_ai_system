import base64
import io
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="GraphFactory")

class GraphFactory:
    """Generates Base64 encoded charts using Matplotlib Agg backend."""

    @classmethod
    def create_chart(cls, payload: dict[str, Any]) -> str | None:
        try:
            chart_type = payload.get("chart_type", "line").lower()
            title = payload.get("title", "Chart")
            x_label = payload.get("x_label", "")
            y_label = payload.get("y_label", "")
            series = payload.get("series", [])

            if not series:
                logger.error("No series data provided for chart.")
                return None

            plt.ioff()
            fig, ax = plt.subplots(figsize=(8, 5))
            cmap = plt.cm.tab10

            if chart_type == "pie":
                data = series[0]
                labels = [str(val) for val in data.get("x", [])]
                sizes = data.get("y", [])
                safe_sizes = [max(0, float(val)) for val in sizes]
                if sum(safe_sizes) == 0:
                    plt.close(fig)
                    return None
                ax.pie(safe_sizes, labels=labels, autopct="%1.1f%%", startangle=90, colors=cmap.colors)
                ax.axis("equal")
            elif chart_type == "bar":
                num_series = len(series)
                if num_series == 0:
                    plt.close(fig)
                    return None
                x_categories = [str(val) for val in series[0].get("x", [])]
                x_indices = range(len(x_categories))
                total_width = 0.8
                bar_width = total_width / num_series
                for i, s in enumerate(series):
                    x_pos = [x + (i - num_series/2 + 0.5) * bar_width for x in x_indices]
                    y_vals = [float(val) if val is not None else 0 for val in s.get("y", [])]
                    ax.bar(x_pos, y_vals, width=bar_width, label=s.get("name", f"Series {i+1}"), color=cmap(i % 10))
                ax.set_xticks(list(x_indices))
                ax.set_xticklabels(x_categories, rotation=45, ha="right")
            elif chart_type == "scatter":
                for i, s in enumerate(series):
                    x_vals = s.get("x", [])
                    y_vals = [float(val) if val is not None else 0 for val in s.get("y", [])]
                    ax.scatter(x_vals, y_vals, label=s.get("name", f"Series {i+1}"), color=cmap(i % 10))
                ax.tick_params(axis='x', rotation=45)
            else:
                for i, s in enumerate(series):
                    x_vals = [str(val) for val in s.get("x", [])]
                    y_vals = [float(val) if val is not None else 0 for val in s.get("y", [])]
                    ax.plot(x_vals, y_vals, marker="o", label=s.get("name", f"Series {i+1}"), color=cmap(i % 10))
                ax.tick_params(axis='x', rotation=45)

            ax.set_title(title)
            ax.set_xlabel(x_label)
            ax.set_ylabel(y_label)
            
            if chart_type != "pie" and len(series) > 1:
                ax.legend()

            if chart_type != "pie":
                ax.grid(axis='y', linestyle='--', alpha=0.7)

            plt.tight_layout()

            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=100)
            plt.close(fig)
            buf.seek(0)
            
            b64_str = base64.b64encode(buf.read()).decode("utf-8")
            return b64_str

        except Exception as e:
            logger.error(f"Failed to generate chart: {e}")
            return None