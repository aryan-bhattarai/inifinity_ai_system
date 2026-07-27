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

# ==========================================
# TOOL SCHEMAS
# ==========================================

class LimitOnlySchema(BaseModel):
    limit: int = Field(
        default=20, 
        description="The maximum number of records to retrieve from the API. Defaults to 20. Max allowed is 500. Only increase this if the user asks for a large comprehensive list. The backend handles pagination automatically."
    )

class LimitAndDateSchema(BaseModel):
    limit: int = Field(
        default=20, 
        description="The maximum number of records to retrieve from the API. Defaults to 20. Max allowed is 500."
    )
    toDate: str = Field(
        description="The exact target date to fetch the statistics for. Must be strictly formatted as a string in YYYY-MM-DD format (e.g., '2025-07-20')."
    )

# ==========================================
# LANGCHAIN TOOLS
# ==========================================

@tool(args_schema=LimitOnlySchema)
def get_dashboard_bulk_count(limit: int = 20) -> Dict[str, Any]:
    """
    Fetches the Dashboard Bulk Count list for the entire organization.
    
    WHAT IT DOES:
    Returns raw statistical COUNTS of people, entities, or items. 
    It will return the total count of Branches, Borrowers, Deposits, active Loans, and Staff members across the system.
    
    WHEN TO USE:
    Use this strictly when the user asks "How many..." (e.g., "How many borrowers do we have?", "What is the total number of branches?").
    Do NOT use this if the user asks about financial amounts, money, currency, or balances.
    
    PARAMETERS:
    - limit (int): How many records to return. Default 20.
    
    RETURNS:
    A JSON dictionary containing a `dataList` array with the statistical counts.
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
    Fetches the Dashboard Bulk Amount list for the entire organization.
    
    WHAT IT DOES:
    Returns FINANCIAL AMOUNTS and currency metrics. 
    It will return the total monetary value of Loan Outstandings, Savings Balances, total Disbursements, and Revenue/Expenses.
    
    WHEN TO USE:
    Use this strictly when the user asks "How much..." or asks about money, currency, or financial volume (e.g., "What is our total savings balance?", "How much is outstanding in loans?").
    Do NOT use this if the user asks for raw counts of people (borrowers/branches).
    
    PARAMETERS:
    - limit (int): How many records to return. Default 20.
    
    RETURNS:
    A JSON dictionary containing a `dataList` array with the financial amounts.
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
    Fetches the Dashboard Count list filtered up to a specific target Date.
    
    WHAT IT DOES:
    Returns the exact same raw statistical COUNTS (Branches, Borrowers, Deposits) as `get_dashboard_bulk_count`, but strictly filtered for the date provided.
    
    WHEN TO USE:
    Use this when the user asks "How many borrowers did we have on July 20th?" or "Total branches as of 2025-01-01".
    
    PARAMETERS:
    - toDate (str): The target date in YYYY-MM-DD format.
    - limit (int): How many records to return. Default 20.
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
    Fetches the Dashboard Amount list filtered up to a specific target Date.
    
    WHAT IT DOES:
    Returns the exact same FINANCIAL AMOUNTS (Savings Balances, Loan Outstandings) as `get_dashboard_bulk_amount`, but strictly filtered for the date provided.
    
    WHEN TO USE:
    Use this when the user asks "What was the total savings balance on July 20th?" or "Financial outstandings as of 2025-01-01".
    
    PARAMETERS:
    - toDate (str): The target date in YYYY-MM-DD format.
    - limit (int): How many records to return. Default 20.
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
    
    WHAT IT DOES:
    Returns a comprehensive list of all registered employees, administrators, and users on the platform.
    The returned data includes internal fields like `userId`, `userName`, `loginName`, and whether they have `isAdmin` privileges.
    
    WHEN TO USE:
    Use this when the user asks to see the list of users, wants to find a specific employee, or wants to check who has admin rights.
    
    PARAMETERS:
    - limit (int): How many records to return. Default 20.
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
