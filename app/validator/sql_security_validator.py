import sqlglot
from sqlglot import exp
from app.config import get_settings
from app.logger.console import ConsoleLogger

logger = ConsoleLogger(name="SQL_Validator")

class SQLSecurityValidator:
    """
    Enterprise-grade SQL AST Validator.
    Parses LLM-generated SQL into an Abstract Syntax Tree (AST) using sqlglot.
    Validates it is strictly a read-only SELECT statement.
    Forcefully limits result sets to protect context windows and server memory.
    Transpiles the final generic SQL into the vendor-specific dialect configured in the system.
    """

    def __init__(self):
        self.settings = get_settings()
        self.target_dialect = self.settings.SQL_DIALECT
        self.max_list_limit = 10

    def validate_and_secure_query(self, raw_sql: str) -> str:
        """
        Parses, validates, caps, and transpiles the SQL string.
        Raises ValueError if the SQL is unsafe or malformed.
        """
        try:
            # 1. Parse SQL into an AST
            # We assume the LLM outputs standard/generic SQL or SQLite/MySQL dialect.
            # Using read="" tells sqlglot to do its best generic parse.
            parsed = sqlglot.parse_one(raw_sql, read="")
            
            # 2. Strict Operation Lock (Must be a SELECT statement)
            if not isinstance(parsed, exp.Select):
                logger.error("Non-SELECT statement rejected by validator", metadata={"sql": raw_sql})
                raise ValueError("SECURITY VIOLATION: Only SELECT statements are permitted.")

            # 3. Data Cap Enforcement (Force LIMIT)
            # Find existing limit if any
            existing_limit = parsed.args.get("limit")
            
            if existing_limit is None:
                logger.info(f"No LIMIT found. Injecting LIMIT {self.max_list_limit}")
                parsed = parsed.limit(self.max_list_limit)
            else:
                # Check if they requested a limit larger than our cap
                try:
                    requested_limit = int(existing_limit.expression.this)
                    if requested_limit > self.max_list_limit:
                        logger.info(f"LLM requested LIMIT {requested_limit}. Overriding to max LIMIT {self.max_list_limit}")
                        parsed = parsed.limit(self.max_list_limit)
                except Exception:
                    # If we can't parse the integer for some reason, forcefully overwrite it
                    logger.info(f"Could not parse requested limit. Overriding to max LIMIT {self.max_list_limit}")
                    parsed = parsed.limit(self.max_list_limit)

            # 4. Transpile to configured enterprise dialect (e.g. tsql for SQL Server)
            final_sql = parsed.sql(dialect=self.target_dialect)
            
            logger.info("SQL Validation and Transpilation Successful", metadata={"original": raw_sql, "transpiled": final_sql})
            return final_sql
            
        except sqlglot.errors.ParseError as e:
            logger.error("SQL Syntax Parse Error", metadata={"error": str(e), "sql": raw_sql})
            raise ValueError(f"SYNTAX ERROR: Could not parse SQL. Please ensure it is valid standard SQL. Details: {e}")
        except ValueError as e:
            raise e
        except Exception as e:
            logger.error("Unexpected error during SQL validation", metadata={"error": str(e)})
            raise ValueError(f"VALIDATION ERROR: An unexpected error occurred: {e}")
