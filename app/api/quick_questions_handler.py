import os
from sqlalchemy import text
from app.services.database_service import DatabaseService
from app.services.user_service import UserContext

# Update questions to match our newly chosen SQL queries
QUICK_QUESTIONS = [
    {
        "id": "q1",
        "question": "What is our total deposit today?",
    },
    {
        "id": "q2",
        "question": "What are our total loans today?",
    },
    {
        "id": "q3",
        "question": "What is our CD Ratio today?",
    },
    {
        "id": "q4",
        "question": "Compare the total deposits between branch 001 and 002.",
    }
]

db = DatabaseService()

def execute_quick_question(question_id: str, user: UserContext, date_ad: str = '2025-07-15') -> str:
    """Executes the optimized SQL query for a quick question and returns a markdown response."""
    
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sql_dir = os.path.join(base_dir, 'database', 'quick-questions-answers')
    
    # We must format the branch list for SQL IN clause (e.g., '001','002')
    # Or just use SQLAlchemy's bind param expansion. For simplicity in raw SQL:
    allowed_branches = list(user.allowed_branches)
    branches_sql = ", ".join(f"'{b}'" for b in allowed_branches)
    
    def read_sql(filename: str) -> str:
        with open(os.path.join(sql_dir, filename), 'r') as f:
            # Replace the parameter placeholder with the actual IN clause string safely
            query = f.read().replace(':branch_codes', f"({branches_sql})")
            return query

    with db.engine.connect() as conn:
        if question_id == "q1":
            query = read_sql('q1_total_deposits.sql')
            result = conn.execute(text(query), {"date_ad": date_ad}).scalar()
            val = float(result) if result else 0
            return f"### Total Deposits\n\nAs of {date_ad}, the total accumulated deposits for your authorized branches stand at **Rs. {val:,.2f}**."

        elif question_id == "q2":
            query = read_sql('q2_total_loans.sql')
            result = conn.execute(text(query), {"date_ad": date_ad}).scalar()
            val = float(result) if result else 0
            return f"### Total Loans\n\nAs of {date_ad}, the total loans disbursed for your authorized branches stand at **Rs. {val:,.2f}**."

        elif question_id == "q3":
            query = read_sql('q3_cd_ratio.sql')
            result = conn.execute(text(query), {"date_ad": date_ad}).scalar()
            val = float(result) if result else 0
            return f"### Credit-Deposit (CD) Ratio\n\nThe current Credit-Deposit (CD) Ratio across your authorized branches is **{val:.2f}%**."

        elif question_id == "q4":
            # Branch Comparison requires access to BOTH branches
            if "001" not in allowed_branches or "002" not in allowed_branches:
                return "⚠️ **Access Denied**: You do not have permission to view data for both Branch 001 and Branch 002."
            
            query = read_sql('q4_branch_comparison.sql')
            rows = conn.execute(text(query), {"date_ad": date_ad}).fetchall()
            
            b1_val = 0
            b2_val = 0
            for row in rows:
                if row[0] == '001': b1_val = float(row[1])
                elif row[0] == '002': b2_val = float(row[1])
                
            return (
                f"### Deposit Comparison: Branch 001 vs Branch 002\n\n"
                f"- **Branch 001**: Rs. {b1_val:,.2f}\n"
                f"- **Branch 002**: Rs. {b2_val:,.2f}\n\n"
                f"*(As of {date_ad})*"
            )

    raise ValueError(f"Unknown quick question ID: {question_id}")
