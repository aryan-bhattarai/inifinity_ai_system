import os
import unittest
from unittest.mock import MagicMock, patch

from app.tools.api_tools import ToolCallService, get_dashboard_bulk_count


class TestApiTools(unittest.TestCase):
    @patch.dict(
        "os.environ",
        {
            "API_BASE_URL": "http://mock/api/v1",
            "API_USERNAME": "admin",
            "API_PASSWORD": "password",
            "API_CLIENT_ID": "client",
        },
    )
    @patch("app.tools.api_tools.urllib.request.urlopen")
    def test_get_token(self, mock_urlopen) -> None:
        mock_response = MagicMock()
        mock_response.read.return_value = (
            b'{"statusCode": 0, "data": {"token": "fake-jwt-token"}}'
        )
        mock_urlopen.return_value.__enter__.return_value = mock_response

        ToolCallService._cached_token = None
        # Force reload from mocked environ
        from app.tools.api_tools import APIServiceConfig

        APIServiceConfig.BASE_URL = os.environ.get("API_BASE_URL")
        APIServiceConfig.USERNAME = os.environ.get("API_USERNAME")
        APIServiceConfig.PASSWORD = os.environ.get("API_PASSWORD")
        APIServiceConfig.CLIENT_ID = os.environ.get("API_CLIENT_ID")

        token = ToolCallService.get_token()
        self.assertEqual(token, "fake-jwt-token")

    @patch.dict(
        "os.environ",
        {
            "API_BASE_URL": "http://mock/api/v1",
            "API_USERNAME": "admin",
            "API_PASSWORD": "password",
            "API_CLIENT_ID": "client",
        },
    )
    @patch("app.tools.api_tools.ToolCallService.make_request")
    def test_get_dashboard_bulk_count_tool(self, mock_make_request) -> None:
        mock_make_request.return_value = {"statusCode": 0, "data": []}

        # Force reload from mocked environ
        from app.tools.api_tools import APIServiceConfig

        APIServiceConfig.BASE_URL = os.environ.get("API_BASE_URL")
        APIServiceConfig.USERNAME = os.environ.get("API_USERNAME")
        APIServiceConfig.PASSWORD = os.environ.get("API_PASSWORD")
        APIServiceConfig.CLIENT_ID = os.environ.get("API_CLIENT_ID")

        # Test tool call via invoke (langchain pattern)
        res = get_dashboard_bulk_count.invoke({"limit": 50})

        mock_make_request.assert_called_once_with(
            "Dashboard/DashboardBulk",
            {"currentPageNumber": 1, "recordsPerPage": 50, "isCountData": 1},
        )
        self.assertEqual(res["statusCode"], 0)


if __name__ == "__main__":
    unittest.main()
