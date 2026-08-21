from unittest.mock import MagicMock

import pytest

from app.services.dashboard_data_service import DashboardDataService


@pytest.fixture
def mock_db():
    db = MagicMock()
    # Mock the execute_query equivalent (but DashboardDataService uses engine.connect() directly)
    # We will mock the inner _execute method to just return the query and params for testing
    return db


@pytest.fixture
def service(mock_db):
    svc = DashboardDataService(db=mock_db)
    # Patch _execute to return query and params so we can assert them
    svc._execute = MagicMock(side_effect=lambda q, p: {"query": q, "params": p})
    return svc


def test_validation_br_code_success(service):
    service._validate_br_code("001")
    service._validate_br_code("BRANCH123")
    assert True


def test_validation_br_code_failure(service):
    with pytest.raises(ValueError):
        service._validate_br_code("INVALID_BRANCH!")


def test_validation_month_code_success(service):
    service._validate_month_code("2080/03")


def test_validation_month_code_failure(service):
    with pytest.raises(ValueError):
        service._validate_month_code("2080-03")
    with pytest.raises(ValueError):
        service._validate_month_code("invalid")


def test_validation_date_success(service):
    service._validate_date("2023-06-21")


def test_validation_date_failure(service):
    with pytest.raises(ValueError):
        service._validate_date("21-06-2023")


def test_get_monthly_flow_no_filters(service):
    result = service.get_monthly_flow(complete_only=False)
    assert "SELECT TOP 50 * FROM v_monthly_flow" in result["query"]
    assert result["params"] == {}


def test_get_monthly_flow_with_filters(service):
    result = service.get_monthly_flow(
        br_code="001", month_code="2080/03", complete_only=True
    )
    assert "BR_CODE = :br_code" in result["query"]
    assert "MONTH_CODE = :month_code" in result["query"]
    assert "IS_MONTH_COMPLETE = 1" in result["query"]
    assert result["params"] == {"br_code": "001", "month_code": "2080/03"}


def test_get_monthly_stock_change(service):
    result = service.get_monthly_stock_change(
        br_code="002", from_month="2079/04", to_month="2079/12", limit=100
    )
    assert "SELECT TOP 100" in result["query"]
    assert "BR_CODE = :br_code" in result["query"]
    assert "MONTH_CODE >= :from_month" in result["query"]
    assert "MONTH_CODE <= :to_month" in result["query"]
    assert result["params"] == {
        "br_code": "002",
        "from_month": "2079/04",
        "to_month": "2079/12",
    }


def test_get_daily_stock(service):
    result = service.get_daily_stock(start_date="2023-01-01", end_date="2023-01-31")
    assert "DATA_AS_OF_DATE >= :start_date" in result["query"]
    assert "DATA_AS_OF_DATE <= :end_date" in result["query"]
    assert result["params"] == {"start_date": "2023-01-01", "end_date": "2023-01-31"}


def test_get_daily_current(service):
    result = service.get_daily_current(br_code="001")
    assert "BR_CODE = :br_code" in result["query"]
    assert result["params"] == {"br_code": "001"}


def test_limit_clamping(service):
    result = service.get_monthly_stock(limit=5000)
    assert f"SELECT TOP {DashboardDataService.MAX_LIMIT}" in result["query"]

    result = service.get_monthly_stock(limit=-10)
    assert "SELECT TOP 1" in result["query"]
