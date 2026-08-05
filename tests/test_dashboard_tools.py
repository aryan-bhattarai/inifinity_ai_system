import pytest
import json
from unittest.mock import patch
from app.tools.dashboard_tools import (
    get_monthly_flow_data,
    get_monthly_stock_data,
    get_daily_snapshot,
    get_data_coverage,
    MonthlyFlowInput,
    DailySnapshotInput
)

@patch("app.tools.dashboard_tools.DashboardDataService")
def test_get_monthly_flow_data_tool(mock_service_class):
    # Setup mock
    mock_instance = mock_service_class.return_value
    mock_instance.get_monthly_flow.return_value = [{"month": "2080/03", "disburse": 1000}]

    # Invoke tool via LangChain tool interface
    result_str = get_monthly_flow_data.invoke({"br_code": "001", "month_code": "2080/03"})
    result = json.loads(result_str)

    # Verify
    assert len(result) == 1
    assert result[0]["disburse"] == 1000
    mock_instance.get_monthly_flow.assert_called_once_with(
        br_code="001",
        month_code="2080/03",
        from_month=None,
        to_month=None,
        complete_only=True
    )

@patch("app.tools.dashboard_tools.DashboardDataService")
def test_get_monthly_flow_data_tool_error(mock_service_class):
    mock_instance = mock_service_class.return_value
    mock_instance.get_monthly_flow.side_effect = ValueError("Invalid br_code")

    result_str = get_monthly_flow_data.invoke({"br_code": "INVALID!"})
    result = json.loads(result_str)

    assert "error" in result
    assert "Invalid br_code" in result["error"]

@patch("app.tools.dashboard_tools.DashboardDataService")
def test_get_daily_snapshot_tool(mock_service_class):
    mock_instance = mock_service_class.return_value
    mock_instance.get_daily_stock.return_value = [{"date": "2023-06-21", "members": 3203}]

    result_str = get_daily_snapshot.invoke({"start_date": "2023-06-21", "end_date": "2023-06-25"})
    result = json.loads(result_str)

    assert len(result) == 1
    assert result[0]["members"] == 3203
    mock_instance.get_daily_stock.assert_called_once_with(
        br_code=None,
        start_date="2023-06-21",
        end_date="2023-06-25"
    )

def test_pydantic_schema_validation():
    # Valid input
    valid = MonthlyFlowInput(br_code="001", month_code="2080/03")
    assert valid.br_code == "001"
    
    # Valid daily input
    valid_daily = DailySnapshotInput(start_date="2023-01-01")
    assert valid_daily.start_date == "2023-01-01"
