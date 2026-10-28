"""Semantic model for the classification tag attached to agent responses.

Defines ``QueryTag`` with category, subcategory, intent, complexity, response type and the
suggested chart type, plus ``to_display_dict`` that renders it with human-readable keys for a
UI. It is a passive data holder with defaults for complexity ("Intermediate"), response type
("KPI") and suggested chart ("None"); it performs no validation beyond pydantic typing.

Depends on:
    - ``pydantic``: ``BaseModel``.

Used by:
    - No importers found in ``app/``, ``tests/``, ``scripts/`` or ``streamlit_app.py`` other than
      the re-export in ``app.models`` (package ``__init__``).
"""

from pydantic import BaseModel


class QueryTag(BaseModel):
    """Structured classification tag for agent responses."""

    category: str
    subcategory: str
    intent: str
    complexity: str = "Intermediate"
    response_type: str = "KPI"
    suggested_chart: str = "None"

    def to_display_dict(self) -> dict[str, str]:
        """Return a clean dict for UI rendering."""
        return {
            "Category": self.category,
            "Subcategory": self.subcategory,
            "Intent": self.intent,
            "Complexity": self.complexity,
            "Response Type": self.response_type,
            "Suggested Chart": self.suggested_chart,
        }
