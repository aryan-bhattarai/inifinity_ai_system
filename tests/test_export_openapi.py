"""Tests for the offline API reference export (``scripts.export_openapi``).

Covers: the exported schema lists the authentication, chat, history and health routes of the real
app; the bridge address is the declared server; the page embeds the schema and is safe to embed (a
description containing ``</script>`` cannot break out); "Try it out" is disabled; and no secret
value from the environment appears in the output.

Production module under test: ``scripts.export_openapi``.

Depends on:
    - ``app.api.main`` (through the script): the schema source; no database is contacted.

Used by:
    - pytest / ``unittest`` discovery.
"""

import json
import os
import re
import unittest

from scripts import export_openapi


class ExportOpenApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = export_openapi.build_schema()
        cls.page = export_openapi.render_page(cls.schema)

    def test_the_real_routes_are_listed(self) -> None:
        paths = set(self.schema["paths"])
        for expected in (
            "/api/auth/login",
            "/api/auth/refresh",
            "/api/auth/logout",
            "/api/chat/stream",
            "/api/chat/quick",
            "/api/conversations",
            "/healthz",
            "/readyz",
        ):
            self.assertIn(expected, paths)

    def test_the_bridge_is_the_declared_server(self) -> None:
        self.assertEqual(self.schema["servers"][0]["url"], "http://localhost:8090")

    def test_the_page_embeds_the_schema_and_disables_try_it_out(self) -> None:
        self.assertIn('"/api/auth/login"', self.page)
        self.assertIn("supportedSubmitMethods: []", self.page)
        self.assertIn("swagger-ui-dist@5.17.14", self.page)

    def test_a_script_end_tag_in_the_schema_cannot_break_out(self) -> None:
        hostile = {
            "openapi": "3.1.0",
            "info": {"title": "x </script><script>alert(1)</script>"},
            "paths": {},
        }
        page = export_openapi.render_page(hostile)
        body = page.split("spec: ", 1)[1].split("dom_id", 1)[0]
        self.assertNotIn("</script>", body)
        self.assertIn("<\\/script>", body)

    def test_the_embedded_schema_is_valid_json(self) -> None:
        body = self.page.split("spec: ", 1)[1].split(",\n    dom_id", 1)[0]
        self.assertEqual(
            json.loads(body.replace("<\\/", "</"))["servers"][0]["url"], "http://localhost:8090"
        )

    def test_no_secret_from_the_environment_is_in_the_output(self) -> None:
        secrets = [
            value
            for key, value in os.environ.items()
            if re.search(r"PASSWORD|SECRET|TOKEN|API_KEY|SIGNING_KEY", key) and len(value) >= 8
        ]
        for value in secrets:
            self.assertNotIn(value, self.page)


if __name__ == "__main__":
    unittest.main()
