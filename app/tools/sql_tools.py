import json

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.services.database_service import DatabaseService


class GetSchemaInput(BaseModel):
    table_names: list[str] | None = Field(
        default=None,
        description="Optional list of specific table names to retrieve. If null, returns all tables in the database.",
    )


@tool("get_database_schema", args_schema=GetSchemaInput)
def get_database_schema(table_names: list[str] | None = None) -> str:
    """
    ALWAYS call this tool BEFORE writing any SQL queries or using the `columns` parameter in dashboard tools.
    You MUST pass specific `table_names` (e.g., ["v_daily_stock"]) to avoid flooding your context window. Only leave it null if you are completely lost and need to discover table names.
    Returns the real, live database schema containing table names, columns, and data types.
    """
    db = DatabaseService()

    try:
        if table_names:
            # Safely format table names for the IN clause
            tables_str = ", ".join([f"'{t}'" for t in table_names])
            query = f"""
                SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE 
                FROM INFORMATION_SCHEMA.COLUMNS 
                WHERE TABLE_NAME IN ({tables_str})
            """
        else:
            query = """
                SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE 
                FROM INFORMATION_SCHEMA.COLUMNS 
            """

        rows = db.execute_query(query)

        if not rows:
            return json.dumps(
                {
                    "error": "No schema information found. Make sure tables exist in the database."
                }
            )

        # Format the schema beautifully into a JSON object
        schema_dict = {}
        for row in rows:
            t_name = row["TABLE_NAME"]
            c_name = row["COLUMN_NAME"]
            d_type = row["DATA_TYPE"]

            if t_name not in schema_dict:
                schema_dict[t_name] = {"columns": []}
            schema_dict[t_name]["columns"].append(f"{c_name} ({d_type})")

        return json.dumps(schema_dict, indent=2)

    except Exception as e:
        return json.dumps({"error": f"Failed to retrieve schema: {e!s}"})


class ExecuteSQLInput(BaseModel):
    query: str = Field(..., description="The standard SQL SELECT query to execute.")


@tool("execute_read_only_sql", args_schema=ExecuteSQLInput)
def execute_read_only_sql(query: str) -> str:
    """
    Executes a read-only SQL SELECT query against the Enterprise Analytics database.
    Your query will be automatically validated, capped at LIMIT 10 (unless aggregated), and transpiled to the correct dialect.
    DO NOT attempt to drop, update, or delete data.
    """
    db = DatabaseService()
    try:
        rows = db.execute_query(query)
        # We use default=str to handle dates/decimals that aren't JSON serializable by default
        return json.dumps(rows, default=str, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Database execution failed: {e!s}"})


sql_tools = [get_database_schema, execute_read_only_sql]
