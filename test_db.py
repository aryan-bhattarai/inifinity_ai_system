import os
from dotenv import load_dotenv
load_dotenv()
from app.tools.sql_tools import get_database_schema

try:
    schema = get_database_schema.invoke({})
    print("=== LIVE DATABASE SCHEMA ===")
    print(schema)
except Exception as e:
    print("FAILED:", str(e))
