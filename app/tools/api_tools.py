import os
import json
import urllib.request
import urllib.error
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from langchain_core.tools import tool

class APIServiceConfig:
    BASE_URL = os.getenv("API_BASE_URL", "http://192.168.50.62:8091/api/v1")
    USERNAME = os.getenv("API_USERNAME", "admin")
    PASSWORD = os.getenv("API_PASSWORD", "61")
    CLIENT_ID = os.getenv("API_CLIENT_ID", "61")
    
    _cached_token: Optional[str] = None

class ToolCallService:
    """Service to handle internal API authentication and HTTP requests."""
    
    @classmethod
    def get_token(cls) -> str:
        if cls._cached_token:
            return cls._cached_token
            
        url = f"{APIServiceConfig.BASE_URL}/Token"
        payload = {
            "userName": APIServiceConfig.USERNAME,
            "password": APIServiceConfig.PASSWORD,
            "clientId": APIServiceConfig.CLIENT_ID
        }
        
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("statusCode") == 0 and "data" in data and "token" in data["data"]:
                    cls._cached_token = data["data"]["token"]
                    return cls._cached_token
                else:
                    raise ValueError(f"Failed to fetch token: {data.get('message')}")
        except Exception as e:
            raise RuntimeError(f"Token generation failed: {e}")

    @classmethod
    def make_request(cls, endpoint: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Generic method to make authenticated POST requests to the internal API."""
        token = cls.get_token()
        url = f"{APIServiceConfig.BASE_URL}/{endpoint}"
        
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}"
            },
            method="POST"
        )
        
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                # Token expired, clear cache and retry once
                cls._cached_token = None
                return cls.make_request(endpoint, payload)
            raise RuntimeError(f"API Request failed: {e.code} - {e.reason}")
        except Exception as e:
            raise RuntimeError(f"API Request failed: {e}")

# TOOL SCHEMAS (Pagination stripped out!)

class LimitOnlySchema(BaseModel):
    limit: int = Field(default=20, description="Max number of records to retrieve (default 20, max 500). Increase this only if you need more data.")

class LimitAndDateSchema(BaseModel):
    limit: int = Field(default=20, description="Max number of records to retrieve (default 20, max 500).")
    toDate: str = Field(description="The date to fetch data for in YYYY-MM-DD format (e.g. '2025-07-20').")

# LANGCHAIN TOOLS

@tool(args_schema=LimitOnlySchema)
def get_dashboard_bulk_count(limit: int = 20) -> Dict[str, Any]:
    """Fetches the Dashboard Bulk Count list (Total counts of branches, borrowers, deposits, etc)."""
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "isCountData": 1
    }
    return ToolCallService.make_request("Dashboard/DashboardBulk", payload)

@tool(args_schema=LimitOnlySchema)
def get_dashboard_bulk_amount(limit: int = 20) -> Dict[str, Any]:
    """Fetches the Dashboard Bulk Amount list (Financial amounts like loan outstandings, savings, disbursements)."""
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "isCountData": 0
    }
    return ToolCallService.make_request("Dashboard/DashboardBulk", payload)

@tool(args_schema=LimitAndDateSchema)
def get_dashboard_count_by_date(toDate: str, limit: int = 20) -> Dict[str, Any]:
    """Fetches the Dashboard count list (counts of borrowers, deposits, etc) filtered by a specific Date."""
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "toDate": toDate,
        "isCountData": 1
    }
    return ToolCallService.make_request("Dashboard/DashboardByDate", payload)

@tool(args_schema=LimitAndDateSchema)
def get_dashboard_amount_by_date(toDate: str, limit: int = 20) -> Dict[str, Any]:
    """Fetches the Dashboard amount list (financial amounts like savings, outstandings) filtered by a specific Date."""
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "toDate": toDate,
        "isCountData": 0
    }
    return ToolCallService.make_request("Dashboard/DashboardByDate", payload)

@tool(args_schema=LimitOnlySchema)
def get_user_list(limit: int = 20) -> Dict[str, Any]:
    """Fetches the list of Users in the system (userId, userName, loginName, isAdmin)."""
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500)
    }
    return ToolCallService.make_request("User/UserList", payload)

def get_all_api_tools() -> List[Any]:
    """Returns the list of all available LangChain API tools."""
    return [
        get_dashboard_bulk_count,
        get_dashboard_bulk_amount,
        get_dashboard_count_by_date,
        get_dashboard_amount_by_date,
        get_user_list
    ]
