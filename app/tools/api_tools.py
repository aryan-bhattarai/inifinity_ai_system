import os
import json
import urllib.request
import urllib.error
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from langchain_core.tools import tool

class APIServiceConfig:
    BASE_URL = os.environ.get("API_BASE_URL")
    USERNAME = os.environ.get("API_USERNAME")
    PASSWORD = os.environ.get("API_PASSWORD")
    CLIENT_ID = os.environ.get("API_CLIENT_ID")

class ToolCallService:
    """Service to handle internal API authentication and HTTP requests."""
    
    _cached_token: Optional[str] = None
    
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

# ==========================================
# TOOL SCHEMAS
# ==========================================

class LimitOnlySchema(BaseModel):
    limit: int = Field(default=20, description="Max records to retrieve. ALWAYS use limit=500 if the user asks for historical totals or does NOT specify a specific date.")

class LimitAndDateSchema(BaseModel):
    limit: int = Field(default=20, description="Max records to retrieve. ALWAYS use limit=500 if you need a comprehensive dataset.")
    toDate: str = Field(description="Target date in YYYY-MM-DD format. ONLY use this tool if the user explicitly provided a date in their request.")

# ==========================================
# LANGCHAIN TOOLS
# ==========================================

@tool(args_schema=LimitOnlySchema)
def get_dashboard_bulk_count(limit: int = 20) -> Dict[str, Any]:
    """
    Returns raw statistical COUNTS of people/entities. 
    Use this for: total number of branches, borrowers, deposits, active loans, etc.
    Do NOT use this for financial money/amounts.
    """
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "isCountData": 1
    }
    return ToolCallService.make_request("Dashboard/DashboardBulk", payload)

@tool(args_schema=LimitOnlySchema)
def get_dashboard_bulk_amount(limit: int = 20) -> Dict[str, Any]:
    """
    Returns FINANCIAL AMOUNTS and currency metrics. 
    Use this for: total loan outstandings, savings balances, total disbursements, revenue/expenses.
    Do NOT use this for raw counts of people (borrowers/branches).
    """
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "isCountData": 0
    }
    return ToolCallService.make_request("Dashboard/DashboardBulk", payload)

@tool(args_schema=LimitAndDateSchema)
def get_dashboard_count_by_date(toDate: str, limit: int = 20) -> Dict[str, Any]:
    """
    Returns raw statistical COUNTS (Branches, Borrowers, Deposits) filtered up to a specific target Date.
    """
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "toDate": toDate,
        "isCountData": 1
    }
    return ToolCallService.make_request("Dashboard/DashboardByDate", payload)

@tool(args_schema=LimitAndDateSchema)
def get_dashboard_amount_by_date(toDate: str, limit: int = 20) -> Dict[str, Any]:
    """
    Returns FINANCIAL AMOUNTS (Savings Balances, Loan Outstandings) filtered up to a specific target Date.
    """
    payload = {
        "currentPageNumber": 1,
        "recordsPerPage": min(limit, 500),
        "toDate": toDate,
        "isCountData": 0
    }
    return ToolCallService.make_request("Dashboard/DashboardByDate", payload)

@tool(args_schema=LimitOnlySchema)
def get_user_list(limit: int = 20) -> Dict[str, Any]:
    """
    Fetches the system User List from the platform.
    Returns userId, userName, loginName, and isAdmin.
    """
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
