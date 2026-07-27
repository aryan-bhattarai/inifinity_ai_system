import unittest
from unittest.mock import patch, MagicMock
from app.tools.api_tools import ToolCallService, get_dashboard_bulk_count

class TestApiTools(unittest.TestCase):
    @patch('app.tools.api_tools.urllib.request.urlopen')
    def test_get_token(self, mock_urlopen) -> None:
        mock_response = MagicMock()
        mock_response.read.return_value = b'{"statusCode": 0, "data": {"token": "fake-jwt-token"}}'
        mock_urlopen.return_value.__enter__.return_value = mock_response
        
        ToolCallService._cached_token = None
        token = ToolCallService.get_token()
        self.assertEqual(token, "fake-jwt-token")
        
    @patch('app.tools.api_tools.ToolCallService.make_request')
    def test_get_dashboard_bulk_count_tool(self, mock_make_request) -> None:
        mock_make_request.return_value = {"statusCode": 0, "data": []}
        
        # Test tool call via invoke (langchain pattern)
        res = get_dashboard_bulk_count.invoke({"limit": 50})
        
        mock_make_request.assert_called_once_with(
            "Dashboard/DashboardBulk", 
            {"currentPageNumber": 1, "recordsPerPage": 50, "isCountData": 1}
        )
        self.assertEqual(res["statusCode"], 0)

if __name__ == "__main__":
    unittest.main()
