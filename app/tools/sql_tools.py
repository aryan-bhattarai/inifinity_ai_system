from typing import Dict, Any, List
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from app.services.local_db_service import LocalDBService
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="SQL_Engine")

class SQLQuerySchema(BaseModel):
    query: str = Field(description="The exact SQLite query to execute against the 'api_results' table.")

@tool(args_schema=SQLQuerySchema)
def query_cached_api_data(query: str) -> List[Dict[str, Any]]:
    """
    Executes a SQL query against the dynamically cached API data.
    
    WHEN TO USE:
    Use this tool IMMEDIATELY after an API tool returns a compression notice telling you that the data was cached into the 'api_results' table.
    Write standard SQLite syntax to aggregate, count, or filter the data.
    Example: SELECT COUNT(DISTINCT branch) FROM api_results;
    """
    logger.info("Executing LLM-generated SQL against local cache", metadata={"query": query})
    db_service = LocalDBService()
    try:
        result = db_service.execute_query(query)
        logger.debug("SQL execution successful", metadata={"rows_returned": len(result)})
        return result
    except Exception as e:
        logger.error("SQL execution failed", metadata={"error": str(e), "query": query})
        return [{"error": str(e)}]
