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
