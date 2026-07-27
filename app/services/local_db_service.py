import sqlite3
import json
from typing import List, Dict, Any
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="LocalDB_Service")

class LocalDBService:
    def __init__(self, db_path: str = ".agent_cache.db"):
        self.db_path = db_path
        
    def _get_sqlite_type(self, value: Any) -> str:
        if isinstance(value, int):
            return "INTEGER"
        elif isinstance(value, float):
            return "REAL"
        return "TEXT"
        
    def load_json(self, table_name: str, data_list: List[Dict[str, Any]]) -> List[str]:
        """Dynamically creates a table and loads the JSON data. Returns column names."""
        if not data_list:
            return []
            
        columns = list(data_list[0].keys())
        
        # Build column definitions based on the first row's types
        col_defs = []
        for col in columns:
            sqlite_type = self._get_sqlite_type(data_list[0][col])
            col_defs.append(f'"{col}" {sqlite_type}')
            
        create_stmt = f'CREATE TABLE IF NOT EXISTS "{table_name}" ({", ".join(col_defs)})'
        
        placeholders = ", ".join(["?" for _ in columns])
        insert_stmt = f'INSERT INTO "{table_name}" ({", ".join([f"{c}" for c in columns])}) VALUES ({placeholders})'
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(f'DROP TABLE IF EXISTS "{table_name}"')
            cursor.execute(create_stmt)
            
            # Prepare data
            rows = []
            for item in data_list:
                row = []
                for col in columns:
                    val = item.get(col)
                    # stringify nested dicts/lists to avoid sqlite errors
                    if isinstance(val, (dict, list)):
                        val = json.dumps(val)
                    row.append(val)
                rows.append(tuple(row))
                
            cursor.executemany(insert_stmt, rows)
            conn.commit()
            logger.info(f"Successfully cached {len(rows)} rows into memory table '{table_name}'.", metadata={"columns": columns})
            
        return columns

    def execute_query(self, query: str) -> List[Dict[str, Any]]:
        """Executes a SQL query against the cached database and returns the result."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(query)
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
