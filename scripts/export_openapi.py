"""Export the API's OpenAPI schema and a self-contained, readable API reference page.

Operator tool. In production the live interactive docs (``/docs``) are switched off on purpose (they
list every route to anyone who can reach the server, and the production start-up check forbids
them). This script generates the same information offline from the application's own code, so it
can never drift from what the server really serves:

    - ``openapi.json``: the OpenAPI 3 schema (import it into Postman, Insomnia or any client generator).
    - ``docs/api_reference.html``: a single page with the Swagger UI viewer and the schema embedded.
      Open it in any browser on any laptop; it needs no connection to the server (the viewer script
      is loaded from a public CDN, so an internet connection is needed to open it). "Try it out" is
      switched off: call the API with curl, Postman or ``scripts/demo_smoke_test.py`` through the
      SSH bridge instead.

Run from the project root after changing any route or model::

    python -m scripts.export_openapi

Depends on:
    - ``app.api.main``: the FastAPI app whose schema is exported (importing it never contacts a
      database).

Used by:
    - Entry point; run manually. Documented in ``docs/deployment.md``.
    - ``tests/test_export_openapi.py``.

Notes:
    - The embedded schema lists the bridge address ``http://localhost:8090`` as the server.
    - The schema is embedded with ``</`` escaped, so its text can never end the surrounding script.
"""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA_FILE = ROOT / "openapi.json"
HTML_FILE = ROOT / "docs" / "api_reference.html"
SWAGGER_UI_VERSION = "5.17.14"
BRIDGE_URL = "http://localhost:8090"

PAGE_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>INFINITY AI API reference</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@{version}/swagger-ui.css">
<style>
  body {{ margin: 0; }}
  .note {{ font: 14px/1.5 system-ui, sans-serif; background: #f3f6fa; border-bottom: 1px solid #d5dde6;
          padding: 10px 24px; color: #1c2b3a; }}
  .note code {{ background: #e3eaf2; padding: 1px 5px; border-radius: 4px; }}
</style>
</head>
<body>
<div class="note">
  Generated from the application code (<code>python -m scripts.export_openapi</code>); the live server has no
  <code>/docs</code> in production. Call the API through the SSH bridge at <code>{bridge}</code> with curl, Postman
  (import <code>openapi.json</code>) or <code>python -m scripts.demo_smoke_test</code>.
</div>
<div id="ui"></div>
<script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@{version}/swagger-ui-bundle.js"></script>
<script>
window.onload = function () {{
  window.ui = SwaggerUIBundle({{
    spec: {spec},
    dom_id: "#ui",
    docExpansion: "list",
    supportedSubmitMethods: []
  }});
}};
</script>
</body>
</html>
"""


def build_schema() -> dict:
    """The application's OpenAPI schema, with the SSH-bridge address as the server."""
    from app.api.main import app

    schema = app.openapi()
    schema["servers"] = [{"url": BRIDGE_URL, "description": "through the SSH bridge"}]
    return schema


def render_page(schema: dict) -> str:
    """The self-contained HTML page with the schema embedded (``</`` escaped)."""
    embedded = json.dumps(schema, ensure_ascii=True).replace("</", "<\\/")
    return PAGE_TEMPLATE.format(version=SWAGGER_UI_VERSION, bridge=BRIDGE_URL, spec=embedded)


def main() -> int:
    """Write ``openapi.json`` and ``docs/api_reference.html``."""
    schema = build_schema()
    SCHEMA_FILE.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n")
    HTML_FILE.write_text(render_page(schema), encoding="utf-8", newline="\n")
    print(f"wrote {SCHEMA_FILE.relative_to(ROOT)} ({len(schema['paths'])} paths)")
    print(f"wrote {HTML_FILE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
