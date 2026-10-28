"""Package for rendering charts from tool payloads.

Contains ``graph_factory.GraphFactory``, which turns a chart description (type, title, labels,
series) into an SVG string using Plotly. The package itself exports nothing.

Depends on:
    - No imports; the package is empty apart from this docstring.

Used by:
    - ``app.tools.analytics_tools`` imports ``app.plotting.graph_factory`` directly.
"""
